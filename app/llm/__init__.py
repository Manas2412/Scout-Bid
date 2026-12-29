"""LLM provider abstraction (Phase 2, Increment 2 part B).

``base`` defines the provider-agnostic ``LLMClient`` interface; ``bedrock``
implements it on AWS Bedrock; ``prompts`` holds the versioned prompt templates.
Swapping providers touches only ``bedrock`` (see engineering_docs/08_PHASE2_PLAN.md
§7 and DECISIONS D24).
"""
