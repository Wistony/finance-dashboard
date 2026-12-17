"""Dashboard pages. Contract for every page module: see README, section "Сторінки дашборда"."""

from . import dynamics, expenses, habits, labels, overview, savings, silpo, trips

PAGES = {
    "/": overview,
    "/expenses": expenses,
    "/dynamics": dynamics,
    "/habits": habits,
    "/labels": labels,
    "/savings": savings,
    "/silpo": silpo,
    "/trips": trips,
}
