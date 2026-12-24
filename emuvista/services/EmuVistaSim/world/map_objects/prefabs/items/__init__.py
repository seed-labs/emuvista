"""Interactive items shared by different buildings and outdoor spaces."""

from .bed import Bed
from .cash_register import CashRegister, Listing, Purchase
from .chair import Chair
from .food import Food

__all__ = ["Bed", "CashRegister", "Chair", "Food", "Listing", "Purchase"]
