"""Migrazione IMAP non distruttiva. Python >= 3.11."""
import argparse
import collections
import getpass
import hashlib
import imaplib
import logging
import re
import ssl
import sys
import time

LOG = logging.getLogger('pec')
LIST_RE = re.compile(rb'^\((.*?)\) (NIL|"(?:\\.|[^"\\])*") (.*)$')

def unquote(s):
    return re.sub(rb'\\(.)', rb'\1', s[1:-1]) if s.startswith(b'"') else s

def quote(s):
    return b'"' + s.replace(b'\\', b'\\\\').replace(b'"', b'\\"') + b'"'

def check(result):
    status, data = result
    if status != 'OK':
        raise RuntimeError(f'IMAP {status}: {data!r}')
    return data

def folders(c):
    out = {}
    for item in check(c.list()):
        if item is None:
            continue
        literal = None
        if isinstance(item, tuple):
            item, literal = item
        m = LIST_RE.match(item)
        if not m:
            raise RuntimeError(f'LIST non riconosciuto: {item!r}')
        flags, sep, name = m.groups()
        name = literal if literal is not None else unquote(name)
        out[name] = (set(flags.lower().split()), None if sep == b'NIL' else unquote(sep))
    return out

def select(c, name):
    check(c.select(quote(name), readonly=True))
    return check(c.uid('SEARCH', None, 'ALL'))[0].split()

def fetch(c, uid):
    data = check(c.uid('FETCH', uid, '(UID FLAGS INTERNALDATE BODY.PEEK[])'))
    parts = [x for x in data if isinstance(x, tuple)]
    if len(parts) != 1 or not isinstance(parts[0][1], bytes):
        raise RuntimeError(f'FETCH incompleto UID {uid!r}')
    meta, raw = parts[0]
    date = re.search(rb'INTERNALDATE ("[^"]+")', meta)
    if not date:
        raise RuntimeError('INTERNALDATE assente')
    flags = imaplib.ParseFlags(meta)
    # Solo flag standard trasferibili; mai Deleted o Recent.
    allowed = {b'\\seen', b'\\answered', b'\\flagged', b'\\draft'}
    flags = b'(' + b' '.join(f for f in flags if f.lower() in allowed) + b')'
    return hashlib.sha256(raw).digest(), raw, flags, date.group(1).decode('ascii')

ANTIVIRUS = {b'x-antivirus', b'x-antivirus-status'}

def split_raw(raw):
    header, sep, body = raw.partition(b'\r\n\r\n')
    if not sep:
        raise RuntimeError('Separatore header/MIME assente')
    fields = []
    for line in header.split(b'\r\n'):
        if line.startswith((b' ', b'\t')) and fields:
            fields[-1] += b'\r\n' + line
        else:
            fields.append(line)
    return fields, body

def antivirus(field):
    return field.partition(b':')[0].lower() in ANTIVIRUS

def key(raw):
    fields, body = split_raw(raw)
    return hashlib.sha256(b'\r\n'.join(f for f in fields if not antivirus(f)) + b'\r\n\r\n' + body).digest()

def equivalent(source, dest):
    if source == dest:
        return True
    sf, sb = split_raw(source)
    df, db = split_raw(dest)
    if sb != db:
        return False
    i = 0
    for field in df:
        if i < len(sf) and field == sf[i]:
            i += 1
        elif not antivirus(field):
            return False
    return i == len(sf)

def index(c, name):
    entries = collections.defaultdict(list)
    for uid in select(c, name):
        raw = fetch(c, uid)[1]
        entries[key(raw)].append((uid, raw))
    return entries

def connect(host, user, password):
    c = imaplib.IMAP4_SSL(host, 993, ssl_context=ssl.create_default_context(), timeout=120)
    check(c.login(user, password))
    return c

def mapping(src, dst, overrides, source_separator=None, dest_separator=None):
    separators = {sep for _, sep in dst.values() if sep is not None}
    if len(separators) > 1 and dest_separator is None:
        raise RuntimeError('Destinazione con separatori multipli: serve mapping manuale')
    ds = dest_separator if dest_separator is not None else next(iter(separators), None)
    if source_separator is not None:
        src = {n: (f, source_separator) for n, (f, _) in src.items()}
    result = {}
    special = [b'\\sent', b'\\drafts', b'\\trash', b'\\junk', b'\\archive']
    for name, (flags, ss) in src.items():
        if b'\\noselect' in flags or b'\\nonexistent' in flags:
            continue
        if name in overrides:
            target = overrides[name]
        elif name.upper() == b'INBOX':
            target = b'INBOX'
        else:
            parts = name.split(ss) if ss else [name]
            # Map special-use folders only when both servers advertise them.
            candidates = [n for n, (f, _) in dst.items() if any(x in flags and x in f for x in special)]
            if len(candidates) > 1:
                raise RuntimeError(f'Mapping ambiguo: {name!r}')
            if candidates:
                target = candidates[0]
            else:
                if len(parts) > 1 and ds is None:
                    raise RuntimeError('Destinazione senza gerarchia')
                if ds and ds != ss and any(ds in p for p in parts):
                    raise RuntimeError(f'Collisione separatore: {name!r}')
                target = (ds or b'').join(parts)
        result[name] = target
    # Propaga mapping delle cartelle padre alle sottocartelle non esplicitamente mappate.
    for name in sorted(result, key=len):
        if name in overrides:
            continue
        ss = src[name][1]
        parents = [p for p in result if p != name and ss and name.startswith(p + ss)]
        if parents and ds:
            p = max(parents, key=len)
            result[name] = result[p] + ds + name[len(p)+len(ss):].replace(ss, ds)
    keys = [v.upper() if v.upper() == b'INBOX' else v for v in result.values()]
    if len(set(keys)) != len(keys):
        raise RuntimeError('Due cartelle origine puntano alla stessa destinazione')
    for target in result.values():
        if target in dst and b'\\noselect' in dst[target][0]:
            raise RuntimeError(f'Destinazione non selezionabile: {target!r}')
    return result

def run(a, s, d):
    src, dst = folders(s), folders(d)
    overrides = dict(tuple(x.encode('ascii') for x in v.split('=', 1)) for v in a.map)
    # Mapping esplicito per il namespace Aruba osservato nel LIST.
    if a.dest_host.lower() == 'imaps.pec.aruba.it':
        for origin, target in ((b'Archivio', b'INBOX.MioArchivio'), (b'Spam', b'INBOX.Spam')):
            if origin in src and (target in dst or origin == b'Archivio'):
                overrides.setdefault(origin, target)
        if b'INBOX.Archivio' not in dst and b'Archivio' in src and b'Archivio' not in overrides:
            raise RuntimeError('Namespace Aruba inatteso: specificare --map Archivio=...')
    for side, listing in (("ORIGINE", src), ("DESTINAZIONE", dst)):
        for name, (flags, sep) in listing.items():
            LOG.info("LIST %s nome=%r separatore=%r flags=%r", side, name, sep, sorted(flags))
    plan = mapping(src, dst, overrides, a.source_separator.encode("ascii") if a.source_separator else None, a.dest_separator.encode("ascii") if a.dest_separator else None)
    if set(overrides) - set(plan):
        raise RuntimeError('Mapping manuale: cartella origine inesistente')
    LOG.info('Modalita: %s', 'EXECUTE' if a.execute else 'DRY RUN (nessuna scrittura)')
    for n, t in plan.items():
        LOG.info('MAP %r -> %r [%s]', n, t, 'ESISTENTE' if t in dst else 'DA CREARE')
    if a.execute and input('Digitare COPIA per confermare il mapping: ') != 'COPIA':
        return
    copied = skipped = missing = 0
    for n, t in plan.items():
        LOG.info("ELABORAZIONE origine=%r destinazione=%r", n, t)
        uids = select(s, n)
        LOG.info('Cartella %r: %d messaggi', n, len(uids))
        existing = index(d, t) if t in dst else collections.defaultdict(list)

        if a.execute and t not in dst:
            LOG.info("CREATE destinazione=%r origine=%r", t, n)
            try:
                check(d.create(quote(t)))
            except Exception as e:
                raise RuntimeError(f"CREATE destinazione={t!r} origine={n!r}: {e}") from e
            dst = folders(d)
            if t not in dst:
                raise RuntimeError(f'CREATE riuscito ma cartella non visibile in LIST: {t!r}')
        for uid in uids:
            digest, raw, flags, date = fetch(s, uid)
            bucket = existing[key(raw)]
            match_index = next((i for i, (_, candidate) in enumerate(bucket) if equivalent(raw, candidate)), None)
            if match_index is not None:
                _, candidate = bucket.pop(match_index)
                skipped += 1
                LOG.info('Gia presente UID origine %s (%s)', uid.decode(), 'SHA256 integrale' if raw == candidate else 'soli header antivirus aggiunti')
                continue
            missing += 1
            if not a.execute:
                continue
            # imaplib.APPEND normalizza CR/LF: rifiuta dati che verrebbero alterati.
            if re.sub(rb'\r\n|\r|\n', b'\r\n', raw) != raw:
                raise RuntimeError(f'UID {uid!r}: terminatori non canonici, copia sospesa')
            append_flags = flags.decode('ascii')
            LOG.info("APPEND destinazione=%r origine=%r UID=%r flags=%r date=%r bytes=%d", t, n, uid, append_flags, date, len(raw))
            before_uids = set(select(d, t))
            d.response('APPENDUID')
            try:
                check(d.append(quote(t), append_flags, date, raw))
            except Exception as e:
                raise RuntimeError(f'APPEND destinazione={t!r} origine={n!r} UID={uid!r}: {e}') from e
            # Verifica indipendente sul server, anche se UIDPLUS non disponibile.
            # Con UIDPLUS si evita di rileggere tutta la cartella.
            response = d.response('APPENDUID')[1]
            match = re.fullmatch(rb'(\d+) (\d+)', response[-1] or b'') if response else None
            after_uids = set(select(d, t))
            validity = d.response('UIDVALIDITY')[1]
            if match and validity and validity[-1] == match[1]:
                candidate_uid = match[2]
            else:
                new_uids = after_uids - before_uids
                if len(new_uids) != 1:
                    raise RuntimeError('APPEND: impossibile identificare univocamente il nuovo UID')
                candidate_uid = next(iter(new_uids))
            candidate = fetch(d, candidate_uid)[1]
            if not equivalent(raw, candidate):
                raise RuntimeError('Differenza non consentita dopo APPEND: arresto')
            LOG.info('Verifica UID destinazione %s: %s', candidate_uid.decode(), 'SHA256 integrale' if raw == candidate else 'soli header antivirus aggiunti')
            copied += 1
            LOG.info('Verificato UID origine %s SHA256 %s (copiati %d)', uid.decode(), digest.hex(), copied)
            if a.limit and copied >= a.limit:
                LOG.info('Limite raggiunto: %d copiati e verificati', copied)
                return
        LOG.info('Cartella completata: %r', n)
    LOG.info('RIEPILOGO: copiati=%d gia_presenti=%d mancanti_rilevati=%d', copied, skipped, missing)

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--execute', action='store_true', help='Abilita scrittura SOLO sulla destinazione')
    p.add_argument('--dry-run', action='store_true', help='Simulazione (default)')
    p.add_argument('--limit', type=int, default=0, help='Numero massimo di nuovi messaggi copiati')
    p.add_argument('--source-host', default='server.pec-email.com')
    p.add_argument('--dest-host', default='imaps.pec.aruba.it')
    p.add_argument('--source-separator', choices=['.', '/'], help='Override esplicito separatore logico origine')
    p.add_argument('--dest-separator', choices=['.', '/'], help='Override esplicito separatore destinazione')
    p.add_argument('--map', action='append', default=[], metavar='ORIGINE=DESTINAZIONE', help='Mapping nomi IMAP wire, ripetibile')
    a = p.parse_args()
    if (a.execute and a.dry_run) or a.limit < 0 or (a.limit and not a.execute):
        p.error('Opzioni incompatibili o limite non valido')
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s', handlers=[logging.StreamHandler(), logging.FileHandler('migrazione_pec.log', encoding='utf-8')])
    s = d = None
    try:
        su = input('PEC origine: ').strip()
        du = input('PEC destinazione: ').strip()
        if not su or not du or su.casefold() == du.casefold():
            raise RuntimeError('Indirizzi vuoti o identici')
        s = connect(a.source_host, su, getpass.getpass('Password origine: '))
        d = connect(a.dest_host, du, getpass.getpass('Password destinazione: '))
        run(a, s, d)
        return 0
    except (Exception, KeyboardInterrupt) as e:
        LOG.error('Operazione interrotta: %s. Verificare e rilanciare in dry run.', e)
        return 1
    finally:
        for c in (s, d):
            if c:
                try: c.logout()
                except Exception: pass

if __name__ == '__main__':
    sys.exit(main())