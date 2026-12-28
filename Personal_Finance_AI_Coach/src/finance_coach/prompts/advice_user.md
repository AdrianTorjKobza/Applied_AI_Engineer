Create a monthly budget review for {{ period }}{% if is_partial %} (month in progress: day {{ days_elapsed }} of {{ days_in_month }}; "projected_*" metrics estimate the month-end){% endif %}.

USER PROFILE
- Savings goal: {{ profile.savings_goal_pct }}% of income
- Goals: {{ profile.goals or "not specified" }}

METRICS (id | label | value)
{% for m in metrics %}
{{ m.id }} | {{ m.label }} | {{ m.display }}
{% endfor %}

OPEN ANOMALIES
{% for a in anomalies %}
- [{{ a.type }}] {{ a.summary }}
{% else %}
- none
{% endfor %}

FOCUS AREAS (most important first)
{% for f in focus %}
- {{ f }}
{% endfor %}

Return: a 2-3 sentence "summary", 2-4 "insights" (with priority) and 2-4 practical "actions".
{% if feedback %}

Your previous answer was rejected by the fact-checker for these reasons. Fix them:
{% for item in feedback %}
- {{ item }}
{% endfor %}
{% endif %}
