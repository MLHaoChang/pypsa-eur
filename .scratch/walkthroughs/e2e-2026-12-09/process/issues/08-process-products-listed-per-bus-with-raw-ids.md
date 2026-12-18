# Process walk 08: Concentrator Production block lists every product bus by raw id; intermediates show 'Delivered 0 t'

Status: needs-triage
Severity: polish
Area: process (WALK-E2E-1, WALK-FIX-1: file)

## What was seen

Guided Results for the Mining Concentrator, PRODUCTION: headings 'ore_rom', 'ore_fine', 'slurry', each with Made / Delivered / Lost / Lost production value / Inventory. 'ore_rom' shows Made 0 t, Delivered 0 t; 'ore_fine' shows Made 170 Mt, Delivered 0 t; 'Lost production value Not modelled' repeats on every block.

## Why it matters

The user's own product (concentrate, the vessel loads) is lost among intermediate streams whose 'Delivered 0 t' reads as a failure.

## Suggested fix

Name the product buses (Crushed ore, Slurry, Concentrate) and show intermediates collapsed, with the delivered product first. Results readers (#2409), so filed.

Files: pages/results (production blocks), template_display_names.py
