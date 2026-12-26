-- All amounts are in sen (100 sen = RM 1).
CREATE TABLE products (
    sku text PRIMARY KEY,
    name text NOT NULL,
    category text NOT NULL,
    finish text NOT NULL,
    description text NOT NULL,
    dimensions text NOT NULL,
    price integer NOT NULL CHECK (price > 0),
    stock integer NOT NULL CHECK (stock >= 0),
    tile integer UNIQUE NOT NULL CHECK (tile BETWEEN 0 AND 8)
);

INSERT INTO products VALUES
('mori-vase','Mori Vase','Ceramics','Moss green','A rounded earthenware vessel with a narrow opening for a handful of stems. The matte glaze has a fine, softly speckled finish.','22 cm high · 19 cm wide',18900,24,0),
('sora-glass','Sora Tumbler','Glassware','Amber','Fine vertical ribs catch the light along the rim of this warm amber glass. A comfortable size for water, juice or an iced coffee.','320 ml · 9 cm high',4900,48,1),
('nami-throw','Nami Throw','Textiles','Natural stripe','Soft woven linen with a narrow chestnut stripe and loose fringes. Fold it over an armchair or spread it at the foot of the bed.','130 × 180 cm',24900,20,2),
('kiri-lamp','Kiri Table Lamp','Lighting','Walnut and linen','A turned walnut base and a pleated shade give this bedside lamp a warm, diffused glow. Takes one E14 LED bulb, sold separately.','36 cm high · 30 cm shade',35900,15,3),
('suna-bowls','Suna Bowls, Set of 2','Ceramics','Speckled sand','Two shallow stoneware bowls with gently sloping sides, sized for pasta and salads. The satin glaze is easy to clean.','21 cm across · 5 cm deep',13900,30,4),
('asa-pitcher','Asa Pitcher','Glassware','Olive','A wide curved handle balances a gently tapered body. The translucent olive glass brings a little colour to a simple table.','1.2 L · 22 cm high',15900,16,5),
('aki-mug','Aki Mug','Ceramics','Terracotta','A generous round handle and a softly rolled rim make this stoneware mug a favourite for a long morning coffee.','350 ml · 8 cm high',6900,35,6),
('ito-cushion','Ito Cushion','Textiles','Sage','A textured linen cover with a concealed zip and a soft cotton insert. Unzip the cover for a gentle cold wash.','45 × 45 cm · insert included',12900,19,7),
('tsuki-lamp','Tsuki Dome Lamp','Lighting','Brushed brass','A low brass dome directs warm light down onto a desk or side table. Takes one E14 LED bulb, sold separately.','31 cm high · 24 cm shade',42900,12,8);

CREATE TABLE orders (
    id uuid PRIMARY KEY,
    session_id uuid NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    delivery text NOT NULL CHECK (delivery IN ('collect','ship')),
    items jsonb NOT NULL,
    subtotal integer NOT NULL CHECK (subtotal > 0),
    shipping integer NOT NULL CHECK (shipping >= 0)
);
CREATE INDEX orders_by_session ON orders(session_id, created_at DESC);
