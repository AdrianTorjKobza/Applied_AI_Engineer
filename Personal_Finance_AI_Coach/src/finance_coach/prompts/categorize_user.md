Categorize these merchants:

| id | merchant | example description | direction | typical amount ({{ currency }}) | count |
|----|----------|---------------------|-----------|------------------|-------|
{% for m in merchants %}
| {{ m.id }} | {{ m.merchant }} | {{ m.example }} | {{ m.direction }} | {{ "%.2f"|format(m.typical_amount) }} | {{ m.count }} |
{% endfor %}
{% if feedback %}

Your previous answer was rejected for these reasons. Fix them and answer again:
{% for item in feedback %}
- {{ item }}
{% endfor %}
{% endif %}
