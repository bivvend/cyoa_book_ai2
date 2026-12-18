SAVE_ROOT = "saves"  # Absolute path or relative to the project root (browser only).

OPENAI_MODEL = "gpt-6.2-sol"

# Optional prices per million tokens, keyed by exact model ID.
# Example shape: {"your-model": {"currency": "USD", "input": ..., "cached_input": ..., "output": ...}}
MODEL_RATES = {}

# Illustration planning uses OPENAI_MODEL. Image settings are copied into each new plan.
ART_COUNT = 4
ART_STYLE = "pen_ink"
ART_IMAGE = {"model": "gpt-image-2.5-flare", "size": "1536x1024", "quality": "medium"}
EMBLEM_ENABLED = True  # One square PNG per motif on the first manuscript build.

FRONT_IMAGE = {**ART_IMAGE, "size": "1024x1536"}

PLOT_REVIEW_ENABLED = False
PLOT_REVIEW_MODEL = "gpt-6.3-astra"  # Optional; the PLOT_REVIEW_MODEL environment variable takes precedence.
