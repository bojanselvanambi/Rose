import unittest
from datetime import datetime, date
from unittest.mock import patch
from mad import IST, MINUTE, Neo, check_bar, history, replay, snapshot


class TestMad(unittest.TestCase):
    def test_stale(self):
        q = dict(exchange_token="1333",display_symbol="HDFCBANK-EQ",lstup_time="1782374657",
                 depth=dict(buy=[dict(price="10",quantity=1)],sell=[dict(price="11",quantity=2)]))
        now = datetime.fromtimestamp(1782374657,IST)
        self.assertTrue(snapshot(q,now)["valid_book"])
        self.assertFalse(snapshot(q,now+MINUTE)["valid_book"])

    def test_replay(self):
        t = datetime(2025,1,2,9,15,tzinfo=IST)
        bars = {s:{t+i*MINUTE:(100,102,98,100,10) for i in range(31)} for s in ("A","B")}
        bars["A"][t+14*MINUTE] = (100,100,99,99,10)
        bars["A"][t+30*MINUTE] = (100,101,100,101,10)
        row, = replay(bars,10)
        self.assertEqual(row["token"],"A")
        self.assertAlmostEqual(row["net"],.009)
        del bars["A"][t+20*MINUTE]
        row, = replay(bars,10)
        self.assertEqual(row["token"],"A")
        self.assertIsNone(row["net"])

    def test_invalid(self):
        with self.assertRaises(ValueError):
            check_bar(["2025-01-01T09:15:00+0530",100,95,92,93,0])

    def test_history(self):
        client = Neo("test")
        body = {"status":"success","interval":"1min","data":{"candles":[
                ["2025-01-02T09:15:00+0530",100,105,95,102,300,0]]}}
        with patch.object(client,"get",return_value=body):
            bars = history(client,["1333"],date(2025,1,2),date(2025,1,3))
            self.assertEqual(len(bars["1333"]),1)
