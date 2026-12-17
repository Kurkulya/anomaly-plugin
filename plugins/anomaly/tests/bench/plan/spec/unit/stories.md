# Expiry list for the pantry
Sources: user, 2026-11-02 · Gathered: 2026-11-02
Why: Nobody notices an item that is about to expire until it is thrown away.
Rules for all stories: dates are local dates. Probe, 2026-11-02: `soon_lines` (pantry/report.py:7) run on three items with 0, 3 and 4 days left gave a line for the first two and none for the third; AC-1 uses these cases.

## 1. As a cook, I want a list of items that expire soon, so that I use them first.
- AC-1 [behaviour]: `soon_lines` returns one line for each item with 0 to 3 days left and no line for any other item.
- AC-2 [behaviour]: `days_left` is negative for an item whose date has passed.

## 2. As a cook, I want expiry to be handled, so that nothing is wasted.
- AC-3 [behaviour]: Expiry handling works correctly.

## 3. As a cook, I want to add items by name, so that the stock stays short.
- AC-4 [behaviour]: `add_item` adds the count to a name that is already in the stock.
- AC-5 [behaviour]: `add_item` cuts a name to 24 characters.

## 4. As a cook, I want to scan a product code, so that I type less.
- AC-6 [behaviour]: A barcode scanner plugged into the kitchen tablet reads a product code and `add_item` adds that item.

## 5. As a cook, I want to remove items, so that the stock is true.
- AC-7 [behaviour]: `remove_item` lowers the count of a name by the given count.
- AC-8 [behaviour]: `remove_item` drops a name when its count reaches 0.

## 6. As a cook, I want to read the list at a glance, so that I decide fast.
- AC-9 [look]: A report line ends with the days left and the word `days`.

## 7. As a cook, I want clean names, so that one item is not stored twice.
- AC-10 [behaviour]: `add_item` writes a name in lower case.
- AC-11 [behaviour]: `add_item` removes the spaces at both ends of a name.


## 8. As a cook, I want a copy of the stock, so that I keep it when the tablet is lost.
- AC-12 [behaviour]: `sync_stock` calls the backup service with the stock and shows the time of the last copy.





## Out of scope
- Phone notifications for expiring items
