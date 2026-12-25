# Pantry list: dates, low stock and labels
Sources: user, 2026-11-02 · Gathered: 2026-11-02
Why: A cook wants to see at a glance what to use first and what to buy.
Rules for all stories: dates are local dates; the CSV rule and the sort rule may disagree somewhere, no case found yet.

## 1. As a cook, I want dates in one format, so that I read them fast.
- AC-1: `format_date` returns a date as `YYYY-MM-DD`.

## 2. As a cook, I want the date in each report row, so that I see what is late.
- AC-2: A report row ends with the expiry date.

## 3. As a cook, I want a CSV file, so that I can open the list in a sheet.
- AC-3: `to_csv` writes one row for each item with the same fields as a report row.

## 4. As a cook, I want to know what is low, so that I buy it in time.
- AC-4: `low_items` returns the names that have 3 or fewer left.
- AC-5: `low_items` returns the names in alphabetical order.

## 5. As a cook, I want a reminder for items that expire, so that I use them first.
- AC-6: `notify_lines` returns one line for each item that is due for a reminder.

## 6. As a cook, I want labels on the shelf, so that I see the danger at the shelf.
- AC-7: A label carries the mark `SOON` on each item that is due for a reminder.

## 7. As a cook, I want the oldest items first, so that I use them first.
- AC-8: `sort_key` puts the row with the oldest expiry first.

## 8. As a cook, I want to know the version, so that I can report a fault.
- AC-9: `--version` prints the package version.

## 9. As a cook, I want short names, so that the report stays narrow.
- AC-10: `clean_name` cuts a name to 24 characters.

## 10. As a cook, I want the CSV in a known order, so that two files can be compared.
- AC-11: `to_csv` writes its rows in the order of the report.

## 11. As a cook, I want rows with one expiry in a fixed order, so that two reports compare.
- AC-12: `sort_rows` lists rows with the same expiry in the order of their names.

## 12. As a cook, I want to know that a name is too long, so that I shorten it.
- AC-13: `is_too_long` is true for a name of more than 24 characters and false for a name of 24 or fewer.

## 13. As a cook, I want a message for an empty stock, so that I do not take it for a fault.
- AC-14: `report` shows a message when the stock is empty.

## 14. As a cook, I want a greeting on a new list, so that I see that the list works.
- AC-15: `greeting` returns a short text for a new list.
