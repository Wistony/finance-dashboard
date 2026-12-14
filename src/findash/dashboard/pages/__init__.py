"""Dashboard pages. Contract for every page module: see README, section "Сторінки дашборда"."""

from . import expenses, overview

PAGES = {
    "/": overview,
    "/expenses": expenses,
}
