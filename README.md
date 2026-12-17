# register.it 2 aruba (PEC)

Migrazione **non distruttiva** dei messaggi PEC via IMAP, da Register.it ad Aruba, con mantenimento della struttura delle cartelle, verifica dei messaggi trasferiti e rilevamento dei duplicati.

Il progetto nasce da una migrazione reale Register.it → Aruba. Lo script è scritto in Python 3.11+ e usa **solo la libreria standard**, senza pacchetti da installare con `pip`.

> [!IMPORTANT]
> **La modalità predefinita è `dry-run`**: legge e confronta le caselle senza scrivere. Per copiare davvero serve `--execute` **e** digitare `COPIA` dopo aver letto il mapping. La casella di origine è aperta in sola lettura; lo script non elimina, sposta o modifica i messaggi.
>
> Verifica sempre la migrazione prima di disattivare il servizio originale.

## Funzioni

- Connessione IMAP con TLS verificato (porta 993); credenziali inserite interattivamente, password nascoste con `getpass`.
- Scansione delle cartelle e ricostruzione delle sottocartelle, inclusi più livelli.
- Mappatura automatica delle cartelle speciali quando i server espongono i flag IMAP (inviata, bozze, cestino, spam).
- Mapping manuale ripetibile tramite `--map "ORIGINE=DESTINAZIONE"`, propagato alle sottocartelle non esplicitamente rimappate.
- Copia di messaggi con flag trasferibili (`\Seen`, `\Answered`, `\Flagged`, `\Draft`) e data interna IMAP originale.
- Verifica immediata di ogni messaggio copiato rileggendolo dal server Aruba.
- Anti-duplicati per **cartella**, per poter ripetere una migrazione interrotta.
- Tolleranza strettamente limitata agli header `X-Antivirus` e `X-Antivirus-Status` aggiunti da Aruba: il corpo MIME e tutti gli header originari devono rimanere invariati. Non vengono esclusi né modificati header antivirus eventualmente già presenti nell'origine.
- Log dettagliato, ma senza salvare le password o il contenuto delle email.

## Requisiti

- Python **3.11 o successivo** su Windows, macOS o Linux.
- Accesso IMAP attivo su **entrambe** le caselle, credenziali valide e spazio sufficiente su Aruba.
- Una casella PEC di origine e una PEC di destinazione con **indirizzi diversi** (lo script rifiuta indirizzi identici).
- Connessione internet verso i rispettivi server sulla porta TCP 993.

Server predefiniti:

| Ruolo | Host | Porta |
| --- | --- | --- |
| Origine Register.it | `server.pec-email.com` | `993` (TLS) |
| Destinazione Aruba PEC | `imaps.pec.aruba.it` | `993` (TLS) |

Gli hostname possono essere modificati con `--source-host` e `--dest-host`. Controlla sempre che corrispondano al servizio effettivamente in uso.

## Avvio rapido

### Opzione 1 — Windows: eseguibile pronto all'uso (consigliata)

Il modo più semplice per iniziare è scaricare **[register2arubaPEC.exe (release v1.0.0)](https://github.com/sim1angeloni/register2arubaPEC/releases/download/v1.0.0/register2arubaPEC.exe)**.

Non occorre installare Python, Git o altri pacchetti. Salva il file in una cartella a tua scelta, apri **PowerShell** in quella cartella ed esegui:

```powershell
.\register2arubaPEC.exe --dry-run
```

Per le successive fasi, usa lo stesso eseguibile:

```powershell
# Prova con un massimo di 5 nuovi messaggi
.\register2arubaPEC.exe --execute --limit 5

# Ricontrolla quanti messaggi mancano
.\register2arubaPEC.exe --dry-run

# Migrazione completa
.\register2arubaPEC.exe --execute

# Verifica finale
.\register2arubaPEC.exe --dry-run
```

> [!NOTE]
> Il file `.exe` della release è destinato a **Windows**. Scaricalo dalla pagina ufficiale [Releases](https://github.com/sim1angeloni/register2arubaPEC/releases/tag/v1.0.0). È un programma da riga di comando: **avvialo da PowerShell**, non con un doppio clic, così puoi vedere i risultati e indicare le opzioni.
>
> Gli esempi qui sotto mostrano `python migrazione_pec.py`: se usi l'eseguibile, sostituisci quel prefisso con `.\register2arubaPEC.exe`. Tutti i parametri, incluso `--map`, funzionano allo stesso modo.

### Opzione 2 — Codice sorgente (Windows, macOS e Linux)

Se preferisci usare o modificare lo script Python, oppure non sei su Windows, clona il repository:

```powershell
git clone https://github.com/sim1angeloni/register2arubaPEC.git
cd register2arubaPEC
python --version
```

Serve **Python 3.11 o successivo**; non sono necessarie dipendenze esterne. Su alcune installazioni Windows, al posto di `python` occorre utilizzare `py -3.11` o `py`.

### 1. Simula (nessuna scrittura)

```powershell
python migrazione_pec.py --dry-run
```

Il programma chiede i due indirizzi PEC e le relative password. Analizza le cartelle, mostra il **mapping** e conclude con un riepilogo dei messaggi già presenti e mancanti. **Esamina le righe `MAP` nel log prima di procedere.** La simulazione non crea cartelle e non copia messaggi.

### 2. Prova con pochi messaggi

```powershell
python migrazione_pec.py --execute --limit 5
```

Controlla il mapping mostrato, quindi digita `COPIA` per confermare. Il programma copierà fino a **cinque nuovi messaggi** e verificherà ciascuna copia. Le cartelle già esistenti non vengono ricreate.

### 3. Ricontrolla

```powershell
python migrazione_pec.py --dry-run
```

Il numero `gia_presenti` dovrebbe aumentare e `mancanti_rilevati` diminuire. Controlla inoltre da webmail Aruba alcuni messaggi, ricevute PEC, allegati e cartelle.

### 4. Esegui la migrazione completa

```powershell
python migrazione_pec.py --execute
```

**Per il trasferimento completo basta togliere `--limit`.** Il programma salta i messaggi riconosciuti già presenti e verifica quelli appena copiati. Al termine, esegui un altro `--dry-run`: in assenza di nuove PEC o modifiche alle caselle, l'obiettivo è `mancanti_rilevati=0`.

> [!CAUTION]
> La cartella **Cestino** di Aruba potrebbe essere sottoposta a svuotamento automatico. Se vuoi conservare permanentemente i messaggi cancellati dell'origine, mappali **prima di iniziare** su una cartella normale, ad esempio `--map "Trash=INBOX.VecchioCestino"`. Vedi gli esempi seguenti.

## Come funziona il mapping

Il mapping è una corrispondenza tra i **nomi delle cartelle IMAP**, non necessariamente i nomi mostrati nella webmail.

1. Lo script esegue `LIST` su entrambi i server e rileva i separatori gerarchici (per esempio `.`).
2. Associa `INBOX` a `INBOX`.
3. Per le cartelle speciali usa i flag IMAP dichiarati dai server, quando disponibili (`\Sent`, `\Drafts`, `\Trash`, `\Junk`, ecc.).
4. Sul server Aruba predefinito mappa `Archivio` dell'origine a **`INBOX.MioArchivio`** (non usa `INBOX.Archivio`, la cartella Archivio di sistema). Se è presente, mappa anche `Spam` verso `INBOX.Spam`.
5. Applica infine gli override manuali e li propaga alle cartelle figlie, salvo un override esplicito più specifico.

Esempio tipico osservato durante la migrazione:

| Register.it (origine) | Aruba (destinazione) |
| --- | --- |
| `INBOX` | `INBOX` |
| `Archivio` | `INBOX.MioArchivio` |
| `Archivio.2020` | `INBOX.MioArchivio.2020` |
| `Archivio.Clienti.Importanti` | `INBOX.MioArchivio.Clienti.Importanti` |
| `Sent` | `INBOX.Inviata` *se i flag speciali sono riconosciuti* |
| `Drafts` | `INBOX.Bozze` *se i flag speciali sono riconosciuti* |
| `Trash` | `INBOX.Cestino` *se i flag speciali sono riconosciuti* |

**Non dare mai per scontato che queste ultime corrispondenze siano identiche per ogni casella:** il mapping effettivo è quello stampato dal programma.

### Personalizzare il mapping

La sintassi è:

```text
--map "CartellaOrigine=CartellaDestinazione"
```

Per impostare un nome diverso per l'archivio:

```powershell
python migrazione_pec.py --dry-run --map "Archivio=INBOX.ArchivioStorico"
```

Tutte le sottocartelle vengono rimappate automaticamente: `Archivio.2020` diventa `INBOX.ArchivioStorico.2020`.

Per evitare di importare i messaggi nel **Cestino di sistema** di Aruba:

```powershell
python migrazione_pec.py --dry-run --map "Trash=INBOX.VecchioCestino"
python migrazione_pec.py --execute --limit 5 --map "Trash=INBOX.VecchioCestino"
python migrazione_pec.py --execute --map "Trash=INBOX.VecchioCestino"
```

Per personalizzare entrambe le destinazioni:

```powershell
python migrazione_pec.py --dry-run `
  --map "Archivio=INBOX.MioArchivio" `
  --map "Trash=INBOX.VecchioCestino"
```

**Usa sempre gli stessi `--map` nei successivi test e nella copia completa.** Cambiare destinazione a migrazione iniziata può causare duplicati distribuiti fra cartelle diverse.

L'argomento `--map` è basato sui nomi IMAP effettivi e in questa versione accetta **solo caratteri ASCII** nel mapping esplicito. I nomi con caratteri non ASCII e le gerarchie IMAP non standard potrebbero non funzionare: prima di `--execute`, verifica il `dry-run`. I nomi cartella letti direttamente con `LIST` sono invece gestiti come byte IMAP.

### Separatore delle cartelle

Se necessario puoi forzare il separatore logico (valori disponibili `.` oppure `/`):

```powershell
python migrazione_pec.py --dry-run --source-separator . --dest-separator .
```

Di norma lascia che siano i server a comunicare il separatore corretto.

## Tutte le opzioni

```text
--dry-run                 Simulazione in sola lettura (predefinita)
--execute                 Abilita la copia su Aruba, previa conferma COPIA
--limit N                 Copia al massimo N messaggi nuovi; solo con --execute
--source-host HOST        IMAP origine (default: server.pec-email.com)
--dest-host HOST          IMAP destinazione (default: imaps.pec.aruba.it)
--source-separator {.,/}  Forza separatore origine
--dest-separator {.,/}    Forza separatore destinazione
--map ORIGINE=DESTINAZIONE  Override ripetibile di cartelle IMAP
```

Puoi consultare l'aiuto integrato con `python migrazione_pec.py --help`.

## Integrità, duplicati e limiti

- Il programma confronta i messaggi recuperati tramite `BODY.PEEK[]`, per **non segnarli come letti** sull'origine. Per le destinazioni già esistenti costruisce un indice dei contenuti della singola cartella.
- Per riconoscere un duplicato, confronta il contenuto dei messaggi. Se Aruba ha aggiunto esclusivamente gli header `X-Antivirus` / `X-Antivirus-Status`, viene considerato equivalente **solo** se il corpo MIME è identico e tutti gli header originali sono presenti e invariati nello stesso ordine.
- Dopo ogni `APPEND`, identifica e rilegge il nuovo messaggio Aruba e applica lo stesso controllo. Qualunque altra differenza provoca l'arresto.
- I flag standard e la data interna IMAP vengono passati all'`APPEND`; alcuni metadati specifici dei provider, UID e eventuali keyword IMAP personalizzate **non** vengono migrati.
- I duplicati sono verificati nella **cartella destinazione corrispondente**, non globalmente fra cartelle. Non è un sistema di backup versionato.
- Una copia può essere riuscita sul server **prima** di un eventuale arresto del processo; un nuovo dry-run ti permette di vedere quali messaggi risultano già presenti.
- La migrazione può essere ripetuta, ma non è una sincronizzazione continua o bidirezionale.
- Per ragioni di integrità, lo script rifiuta messaggi con terminatori di riga non canonici, invece di alterarne silenziosamente i byte.
- Il confronto dei byte MIME **non** equivale alla verifica crittografica delle firme delle PEC. Verifica gli originali, le ricevute e gli allegati anche con un client/servizio adeguato.

## Log e riservatezza

Per ogni avvio, lo script scrive informazioni a video e aggiunge messaggi al file locale `migrazione_pec.log`. Nei log possono comparire **nomi delle cartelle, UID, dimensioni e hash**: non pubblicarli senza controllarli. Lo script non scrive le password in chiaro; comunque evita di salvare credenziali in shell history o file di configurazione.

Non caricare nel repository credenziali, log reali, backup `.eml` o interi archivi PEC. Il `.gitignore` esistente è stato integrato con esclusioni dedicate.

## Verifiche e test

```powershell
python -m unittest discover -s tests -v
python -m py_compile migrazione_pec.py
```

I test unitari non richiedono credenziali né accesso alle caselle. È stato inoltre verificato sul campo un trasferimento Register.it → Aruba; **ogni nuova migrazione va comunque provata con `--limit` e controllata**.

## Risoluzione problemi

| Sintomo | Cosa controllare |
| --- | --- |
| `CREATE` con errore sul nome | Verifica namespace Aruba, separatore e righe `MAP`; usa `INBOX.NomeCartella` anziché un nome fuori namespace. |
| `APPEND ... Invalid characters in atom` | Controlla il formato dei flag; in questo progetto `APPEND` riceve flag IMAP come stringa, non come `bytes`. |
| `Differenza non consentita dopo APPEND` | Non ignorare il controllo: il server ha restituito byte inattesi. Esamina la copia in sola lettura prima di riprovare. |
| Conteggio `mancanti_rilevati` inatteso | Controlla mapping, messaggi già presenti e nuove PEC arrivate; i conteggi sono per singola cartella. |
| `Mapping ambiguo` | I server hanno fornito più cartelle speciali compatibili: usa mapping espliciti e verifica il dry-run. |
| Errore di login/connessione | Verifica host, IMAP abilitato, credenziali, disponibilità della porta 993 e eventuali requisiti specifici della PEC. |

## Licenza

Distribuito sotto licenza **GNU v3.0**. Consulta il file [`LICENSE`](LICENSE) presente nel repository.
