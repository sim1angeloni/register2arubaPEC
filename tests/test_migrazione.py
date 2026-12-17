"""Unit tests: no network or credentials required."""
import unittest
from migrazione_pec import equivalent, key, mapping, split_raw


class MessageEquivalenceTests(unittest.TestCase):
    SOURCE = b'From: sender@example.test\r\nSubject: Test\r\nX-Antivirus: original\r\n\r\nbody\r\n'

    def test_exact_message(self):
        self.assertTrue(equivalent(self.SOURCE, self.SOURCE))
        self.assertEqual(key(self.SOURCE), key(self.SOURCE))

    def test_aruba_antivirus_headers_can_be_added(self):
        target = self.SOURCE.replace(
            b'\r\n\r\n',
            b'\r\nX-Antivirus: Aruba\r\nX-Antivirus-Status: clean\r\n\r\n',
            1,
        )
        self.assertTrue(equivalent(self.SOURCE, target))
        self.assertEqual(key(self.SOURCE), key(target))

    def test_original_antivirus_header_cannot_be_removed(self):
        target = self.SOURCE.replace(b'X-Antivirus: original\r\n', b'')
        self.assertFalse(equivalent(self.SOURCE, target))

    def test_original_antivirus_header_cannot_be_modified(self):
        target = self.SOURCE.replace(b'X-Antivirus: original', b'X-Antivirus: modified')
        self.assertFalse(equivalent(self.SOURCE, target))

    def test_other_header_cannot_be_added(self):
        target = self.SOURCE.replace(b'\r\n\r\n', b'\r\nX-Other: changed\r\n\r\n')
        self.assertFalse(equivalent(self.SOURCE, target))

    def test_subject_change_is_rejected(self):
        self.assertFalse(equivalent(self.SOURCE, self.SOURCE.replace(b'Subject: Test', b'Subject: Other')))

    def test_mime_body_change_is_rejected(self):
        self.assertFalse(equivalent(self.SOURCE, self.SOURCE.replace(b'body', b'altered')))

    def test_folded_header_supported(self):
        raw = b'Subject: first\r\n second\r\n\r\nbody'
        self.assertEqual(split_raw(raw)[0], [b'Subject: first\r\n second'])

    def test_missing_header_body_separator_rejected(self):
        with self.assertRaises(RuntimeError):
            split_raw(b'Subject: no separator')


class FolderMappingTests(unittest.TestCase):
    def setUp(self):
        self.src = {
            b'Archivio': (set(), b'.'),
            b'Archivio.2020': (set(), b'.'),
            b'Archivio.2020.Clienti': (set(), b'.'),
            b'INBOX': (set(), b'.'),
            b'Sent': ({b'\\sent'}, b'.'),
            b'Trash': ({b'\\trash'}, b'.'),
            b'Trash.Old': (set(), b'.'),
        }
        self.dst = {
            b'INBOX': (set(), b'.'),
            b'INBOX.Inviata': ({b'\\sent'}, b'.'),
            b'INBOX.Cestino': ({b'\\trash'}, b'.'),
        }

    def test_manual_parent_mapping_propagates(self):
        result = mapping(self.src, self.dst, {b'Archivio': b'INBOX.MioArchivio'})
        self.assertEqual(result[b'Archivio.2020.Clienti'], b'INBOX.MioArchivio.2020.Clienti')
        self.assertEqual(result[b'INBOX'], b'INBOX')
        self.assertEqual(result[b'Sent'], b'INBOX.Inviata')

    def test_trash_can_be_kept_out_of_system_bin(self):
        result = mapping(self.src, self.dst, {b'Trash': b'INBOX.VecchioCestino'})
        self.assertEqual(result[b'Trash.Old'], b'INBOX.VecchioCestino.Old')

    def test_explicit_child_override_wins(self):
        result = mapping(self.src, self.dst, {
            b'Archivio': b'INBOX.MioArchivio',
            b'Archivio.2020': b'INBOX.AltraCartella',
        })
        self.assertEqual(result[b'Archivio.2020.Clienti'], b'INBOX.AltraCartella.Clienti')

    def test_duplicate_targets_rejected(self):
        with self.assertRaises(RuntimeError):
            mapping(self.src, self.dst, {
                b'Archivio': b'INBOX.Duplicato',
                b'Sent': b'INBOX.Duplicato',
            })


if __name__ == '__main__':
    unittest.main()
