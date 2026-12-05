# изменено 2026-11-25 20:40
from contextlib import nullcontext
import unittest
from unittest.mock import Mock, patch

from admin import arenda_db as arenda


class MoveRentalTest(unittest.TestCase):
    @staticmethod
    def connection(row):
        conn = Mock()
        conn.transaction.return_value = nullcontext()
        conn.execute.return_value.fetchone.return_value = row
        return conn

    def test_move_locks_one_card_and_marks_manual_section(self):
        for old, target, value in ((False, "car_own", True), (True, "car_rent", False)):
            with self.subTest(target=target):
                conn = self.connection(("car_rent", old, True, False, None, ["price"]))
                with patch.object(arenda, "_db", return_value=nullcontext(conn)):
                    self.assertEqual(arenda.move_rental(128, target), target)
                self.assertEqual(conn.execute.call_count, 2)
                select, update = conn.execute.call_args_list
                self.assertIn("FOR UPDATE", select.args[0])
                self.assertEqual(select.args[1], (128,))
                self.assertIn("array_append", update.args[0])
                self.assertEqual(update.args[1], (value, 128))

    def test_repeated_move_preserves_existing_manual_section(self):
        conn = self.connection(("car_rent", True, True, False, None, ["kind", "price"]))
        with patch.object(arenda, "_db", return_value=nullcontext(conn)):
            self.assertEqual(arenda.move_rental(128, "car_own"), "car_own")
        self.assertEqual(conn.execute.call_count, 1)

    def test_unavailable_cards_are_rejected(self):
        for row in (None, ("driver_wanted", False, True, False, None, []),
                    ("car_rent", False, False, False, None, []),
                    ("car_rent", False, True, True, None, []),
                    ("car_rent", False, True, False, 220, [])):
            with self.subTest(row=row):
                conn = self.connection(row)
                with patch.object(arenda, "_db", return_value=nullcontext(conn)), self.assertRaises(arenda.ModerationError):
                    arenda.move_rental(128, "car_own")
                self.assertEqual(conn.execute.call_count, 1)

    def test_unknown_section_does_not_access_database(self):
        with patch.object(arenda, "_db") as connect, self.assertRaises(arenda.ModerationError):
            arenda.move_rental(128, "driver_wanted")
        connect.assert_not_called()
