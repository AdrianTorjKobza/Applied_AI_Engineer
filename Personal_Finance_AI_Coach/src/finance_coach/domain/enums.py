"""Fixed category taxonomy and other enumerations."""

from enum import StrEnum


class Category(StrEnum):
    """Fixed v1 transaction taxonomy (also used as the LLM structured-output enum)."""

    INCOME = "income"
    HOUSING = "housing"
    UTILITIES = "utilities"
    GROCERIES = "groceries"
    DINING = "dining"
    TRANSPORT = "transport"
    SHOPPING = "shopping"
    ENTERTAINMENT = "entertainment"
    SUBSCRIPTIONS = "subscriptions"
    HEALTH = "health"
    EDUCATION = "education"
    TRAVEL = "travel"
    PERSONAL_CARE = "personal_care"
    SAVINGS = "savings"
    FEES = "fees"
    OTHER = "other"


CATEGORY_DESCRIPTIONS: dict[Category, str] = {
    Category.INCOME: "Salary, freelance payments, refunds, interest and other money received",
    Category.HOUSING: "Rent, mortgage, service charges, district cooling, home maintenance",
    Category.UTILITIES: "Electricity & water, mobile and home internet, gas",
    Category.GROCERIES: "Supermarkets, hypermarkets, online grocery delivery",
    Category.DINING: "Restaurants, cafes, coffee shops, food delivery apps, brunches",
    Category.TRANSPORT: "Taxis, ride hailing, fuel, tolls, public transport, parking, car service",
    Category.SHOPPING: "Online marketplaces, electronics, clothing, furniture, jewellery, watches",
    Category.ENTERTAINMENT: "Cinemas, events, games, leisure activities",
    Category.SUBSCRIPTIONS: "Recurring digital services: streaming, music, cloud storage, software",
    Category.HEALTH: "Pharmacies, clinics, hospitals, gyms and fitness memberships, insurance",
    Category.EDUCATION: "Courses, books, tuition, school fees",
    Category.TRAVEL: "Flights, hotels, holiday bookings, travel agencies",
    Category.PERSONAL_CARE: "Barbers, salons, spas, cosmetics",
    Category.SAVINGS: "Transfers to own savings or investment accounts",
    Category.FEES: "Bank fees, card fees, charges, fines",
    Category.OTHER: "Cash withdrawals, transfers to people, anything that does not fit elsewhere",
}

# 50/30/20 grouping used by the metrics service.
NEEDS: frozenset[Category] = frozenset(
    {
        Category.HOUSING,
        Category.UTILITIES,
        Category.GROCERIES,
        Category.TRANSPORT,
        Category.HEALTH,
        Category.EDUCATION,
        Category.FEES,
    }
)
WANTS: frozenset[Category] = frozenset(
    {
        Category.DINING,
        Category.SHOPPING,
        Category.ENTERTAINMENT,
        Category.SUBSCRIPTIONS,
        Category.TRAVEL,
        Category.PERSONAL_CARE,
        Category.OTHER,
    }
)
# Categories that are not "spending" for budgeting purposes.
NON_SPEND: frozenset[Category] = frozenset({Category.INCOME, Category.SAVINGS})


class CategorySource(StrEnum):
    """How a transaction obtained its category."""

    PENDING = "pending"
    RULE = "rule"
    CACHE = "cache"
    LLM = "llm"
    USER = "user"
    FALLBACK = "fallback"


class RuleSource(StrEnum):
    """Origin of a merchant rule."""

    SEED = "seed"
    USER = "user"
    LLM = "llm"  # cached confident LLM decision


class AnomalyType(StrEnum):
    """Supported deterministic anomaly detectors."""

    AMOUNT_OUTLIER = "amount_outlier"
    CATEGORY_SPIKE = "category_spike"
    DUPLICATE_CHARGE = "duplicate_charge"
    NEW_MERCHANT_HIGH_AMOUNT = "new_merchant_high_amount"
    SUBSCRIPTION_PRICE_CHANGE = "subscription_price_change"


class AnomalyStatus(StrEnum):
    """User triage status for an anomaly."""

    NEW = "new"
    CONFIRMED = "confirmed"
    DISMISSED = "dismissed"
