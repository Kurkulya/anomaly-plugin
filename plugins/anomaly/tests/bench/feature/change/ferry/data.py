"""The sailings of the ferry service, held as data."""

# Holiday sailings are not listed here: notices AC-2 owns the holiday timetable.

# Each sailing: departs from, departs at (HH:MM), goes to, crossing time in minutes.
SAILINGS = (
    ('Aster Quay', '07:10', 'Birch Point', 25),
    ('Aster Quay', '08:40', 'Gull Island', 75),
    ('Aster Quay', '12:00', 'Birch Point', 25),
    ('Aster Quay', '17:30', 'Dune Steps', 60),
    ('Birch Point', '07:50', 'Aster Quay', 25),
    ('Birch Point', '18:00', 'Aster Quay', 25),
    ('Birch Point', '09:30', 'Gull Island', 75),
    ('Gull Island', '10:15', 'Aster Quay', 75),
    ('Gull Island', '16:20', 'Birch Point', 75),
    ('Dune Steps', '19:00', 'Aster Quay', 60),
)
