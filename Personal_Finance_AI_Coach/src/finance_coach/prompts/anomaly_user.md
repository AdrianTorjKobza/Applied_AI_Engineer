Detector: {{ type }}
Summary: {{ summary }}
Merchant: {{ merchant or "n/a" }}
Category: {{ category or "n/a" }}
Facts:
{% for key, value in evidence.items() %}
- {{ key }}: {{ value }}
{% endfor %}
Transactions involved:
{% for t in transactions %}
- {{ t.booked_on }} | {{ t.merchant }} | {{ "%.2f"|format(-t.amount if t.amount < 0 else t.amount) }} {{ currency }} {{ "out" if t.amount < 0 else "in" }}
{% endfor %}
