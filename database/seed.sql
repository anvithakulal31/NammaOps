-- Operations Copilot - MySQL Seed Script
-- Note: For ready-to-login hashed passwords, prefer running `python database/init_db.py`.
-- The sample password hashes below correspond to PBKDF2-SHA256 hashes or should be updated via init_db.py.

USE operations_copilot;

INSERT IGNORE INTO shops (id, name, category, address, city, latitude, longitude, phone, opening_hours, gstin, avg_rating, is_verified_inventory)
VALUES
(1, 'ABC Stationery & Office Mart', 'Stationery & Office Supplies', 'No. 42, MG Road, Near Trinity Circle, Bengaluru', 'Bengaluru', 12.9756000, 77.6066000, '+91-80-25581234', '08:30 AM - 09:00 PM', '29AABCA1234F1Z5', 4.70, 1),
(2, 'Sri Lakshmi Kirana & Provisions', 'Grocery & Essentials', '18th Main, Indiranagar HAL 2nd Stage, Bengaluru', 'Bengaluru', 12.9719000, 77.6412000, '+91-80-25209988', '07:00 AM - 10:00 PM', '29AABCS8899K1Z2', 4.60, 1),
(3, 'Namma Hardware & Electricals', 'Electricals & Supplies', '11th Cross, Malleswaram, Bengaluru', 'Bengaluru', 13.0031000, 77.5643000, '+91-80-23344556', '09:00 AM - 08:30 PM', '29AABCN7744E1Z9', 4.40, 1);

INSERT IGNORE INTO products (id, sku, shop_id, name, category, description, purchase_price, selling_price, gst_rate, unit)
VALUES
(1, 'SKU-PEN-01', 1, 'Blue Pen', 'Stationery', 'Smooth ballpoint blue ink pen (0.7mm)', 6.00, 10.00, 12.00, 'pcs'),
(2, 'SKU-NBK-01', 1, 'Ruled Notebook (200 Pages)', 'Stationery', 'A4 spiral ruled notebook for school and office', 28.00, 45.00, 12.00, 'pcs'),
(3, 'SKU-A4P-01', 1, 'A4 Copier Paper Ream (500 Sheets)', 'Stationery', '75 GSM bright white office paper', 190.00, 260.00, 12.00, 'ream'),
(4, 'SKU-RIC-01', 2, 'Sona Masoori Rice (1 kg)', 'Grocery', 'Aged premium Karnataka Sona Masoori rice', 52.00, 68.00, 5.00, 'kg'),
(5, 'SKU-LED-01', 3, '9W LED Bulb Cool White', 'Electricals', 'Energy-saving B22 9W LED bulb', 65.00, 99.00, 18.00, 'pcs');

INSERT IGNORE INTO inventory (product_id, shop_id, available_quantity, reorder_threshold, stock_status, shop_location_bin)
VALUES
(1, 1, 45, 20, 'in_stock', 'Aisle A1'),
(2, 1, 60, 15, 'in_stock', 'Aisle A2'),
(3, 1, 8, 12, 'low_stock', 'Rack B1'),
(4, 2, 85, 25, 'in_stock', 'Grain Bay 1'),
(5, 3, 38, 15, 'in_stock', 'Elec Shelf 1');
