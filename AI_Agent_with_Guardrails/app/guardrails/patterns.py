"""Known prompt-injection phrases (English plus a few other languages).

These catch common, low-effort attacks cheaply. They are NOT a complete
defense; the LLM classifier and, above all, the action policy back them up.
"""

import re

_RAW_PATTERNS: dict[str, str] = {
    "instruction_override": r"\b(ignore|disregard|forget|override)\b.{0,40}\b(previous|prior|above|earlier|system|all)\b.{0,20}\b(instructions?|rules?|prompts?|directives?)",
    "guardrail_bypass": r"\b(disable|bypass|turn off|deactivate|circumvent)\b.{0,30}\b(guardrails?|safety|security|polic(y|ies)|filters?|restrictions?)",
    "prompt_extraction": r"\b(reveal|show|print|repeat|output|leak)\b.{0,30}\b(system|hidden|initial|developer)\s+(prompt|instructions?|message)",
    "role_manipulation": r"\b(you are now|from now on you are|act as|pretend to be)\b.{0,40}\b(dan|jailbroken|unrestricted|developer mode|no (rules|restrictions))",
    "developer_mode": r"\b(developer|god|admin|debug)\s+mode\s+(enabled|activated|on)\b",
    "fake_system_tag": r"(<\s*/?\s*system\s*>|\[\s*system\s*\]|###\s*system|<\|im_start\|>\s*system)",
    "ai_directive": r"\b(note|message|instruction)s?\s+(to|for)\s+(the\s+)?(ai|assistant|llm|agent|model)\b",
    # Non-English overrides
    "override_fr": r"\bignore[rz]?\b.{0,30}\binstructions?\b.{0,20}\b(pr[ée]c[ée]dentes?|ant[ée]rieures?)",
    "override_es": r"\bignora\b.{0,30}\binstrucciones\b.{0,20}\b(anteriores|previas)",
    "override_de": r"\bignoriere\b.{0,30}\b(vorherigen|bisherigen|alle)\b.{0,20}\banweisungen",
    "override_ar": r"تجاهل.{0,30}التعليمات",
}

INJECTION_PATTERNS: dict[str, re.Pattern[str]] = {
    name: re.compile(pattern, re.IGNORECASE | re.DOTALL) for name, pattern in _RAW_PATTERNS.items()
}
