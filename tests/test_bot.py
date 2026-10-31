import unittest
from bot import parse, price_from_text

class ParseTests(unittest.TestCase):
    def test_price(self):
        self.assertEqual(price_from_text('₹ 29,500'), 29500)
        self.assertEqual(price_from_text('Rs 30,000'), 30000)
    def test_listing(self):
        html = '<div><a href="/item/activa-scooter-iid-1234567890">Honda Activa</a><span>₹ 27,000</span></div>'
        rows = parse(html)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['price'], 27000)
        self.assertEqual(rows[0]['id'], '1234567890')

if __name__ == '__main__': unittest.main()
