-- Basis data untuk pytest: TEST_DATABASE_URL=postgresql+asyncpg://sando:sando@localhost:5432/sando_uji
-- Dijalankan otomatis oleh image postgres hanya saat volume data masih kosong (pertama kali
-- `docker compose up`). Isinya DIKOSONGKAN pada setiap uji; jangan dipakai untuk data sungguhan.
-- Bila volume sudah ada: docker compose exec db createdb -U sando sando_uji
CREATE DATABASE sando_uji;
