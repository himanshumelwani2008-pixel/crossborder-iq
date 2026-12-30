import importlib.util, json, unittest
from pathlib import Path
from unittest.mock import patch, Mock
ROOT=Path(__file__).resolve().parents[1]
FX=ROOT/'01_fx_rates'
spec=importlib.util.spec_from_file_location('refresh_fx',ROOT/'scripts'/'refresh_fx_rates.py')
mod=importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
class LiveFXSchemaTests(unittest.TestCase):
 def test_fallback_uses_standard_schema(self):
  data=json.loads((FX/'latest_rates_fallback.json').read_text())
  self.assertIn('rates',data); self.assertNotIn('quotes',data)
  self.assertIn('USD_INR',data['rates'])
  self.assertEqual(data['rates']['USD_INR']['status'],'fallback')
  self.assertIn('as_of',data['rates']['USD_INR'])
 def test_ecb_derivation(self):
  response=Mock(); response.raise_for_status.return_value=None
  response.json.return_value=[
   {'base':'EUR','quote':'INR','rate':100.0,'date':'2026-12-24'},
   {'base':'EUR','quote':'USD','rate':1.1,'date':'2026-12-24'}]
  with patch.object(mod.requests,'get',return_value=response) as get:
   data=mod.fetch(['USD'])
  self.assertAlmostEqual(data['rates']['USD_INR']['value'],100/1.1)
  self.assertIn('/v2/providers/ecb/rates',get.call_args.args[0])
  self.assertEqual(data['rates']['USD_INR']['status'],'live')
 def test_rejects_missing_inr(self):
  response=Mock(); response.raise_for_status.return_value=None; response.json.return_value=[]
  with patch.object(mod.requests,'get',return_value=response):
   with self.assertRaises(ValueError): mod.fetch(['USD'])
if __name__=='__main__': unittest.main()
