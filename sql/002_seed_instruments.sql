-- Paper-trading instrument specs. These are TYPICAL values. Real specs differ by broker/exchange:
-- confirm against the venue's contract specification before any live use.
INSERT INTO instruments(symbol,venue,asset_class,tick_size,tick_value,min_size,size_step,max_size,quote_ccy,base_ccy) VALUES
 ('EURUSD','paper-fx','forex',0.00001,1.00,0.01,0.01,50,'USD','EUR'),   -- 1 lot=100,000 EUR; $1 per tick per lot
 ('XAUUSD','paper-fx','forex',0.01,1.00,0.01,0.01,20,'USD','XAU'),      -- 1 lot=100 oz; $1 per tick per lot (broker-dependent)
 ('BTCUSDT','paper-crypto','crypto',0.01,0.01,0.0001,0.0001,10,'USDT','BTC') -- size in BTC; USDT treated as USD
ON CONFLICT (symbol) DO NOTHING;
