# Compress and cache the frontend files

Status: ready-for-human
Type: task

The server sends no compression and no `Cache-Control` for the built frontend (`pypsa-gui/backend/main.py:1736,1831,1845,1863`). The main script is 5.88 MB, or 1.69 MB with gzip.

## Measured, median of 3

| First load of the app | Now | With gzip and long caching |
| --- | --- | --- |
| Bytes | 6.5 MB | 1.9 MB |
| Usable, 20 Mbit/s and 40 ms | 2.9 s | 1.1 s |
| Usable, same machine | 0.37 s | 0.46 s |

A repeat visit gains nothing in time. Compressing on the fly costs about 0.1 s on the same machine, so compress at build time instead.

## What to do

- Write `.gz` files during the build and serve them to browsers that accept them.
- Mark the hashed files under `/assets` as cacheable for a year. Not the HTML page, and not `/fonts`, whose names carry no hash.

## Not included

API responses would shrink too: the largest goes from 1.92 MB to 0.45 MB for 10 ms of work. That needs a security look first, because compressing secrets next to user input can leak them. Event streams must stay uncompressed.

## Done when

- A first load at 20 Mbit/s is under 1.5 s, and a load on the same machine is no slower than now.

Size: S.

Source: `.scratch/performance-2026-12-22/README.md`.

## Comments

Built 2026-12-22.

Median of 7 loads of the project list, before and after in turn on one machine:

| | Before | After |
| --- | --- | --- |
| Bytes, first load | 6.06 MB | 1.83 MB |
| First load, 20 Mbit/s and 40 ms | 3.06 s | 1.24 s |
| First load, same machine | 0.51 s | 0.49 s |
| Repeat load, 20 Mbit/s and 40 ms | 0.50 s | 0.56 s |

- The repeat load is slower because the page and `/brand.css` are now fetched every time. Before, a browser could keep both after an update.
- `/brand.css` is `no-store`: with `no-cache`, the back button paired an updated page with the old styles (seen in Chromium). The built pages also ask for it with a hash of its content, so a copy kept from before this change is not used.
- A window left open across an update still fails to load a script it had not opened yet, as before. Fonts, images and 3D models have no hash, so it can get a newer one of those (issue 14).
