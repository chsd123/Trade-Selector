
import os
from openai import OpenAI

DEFAULT_BASE_URL = "https://dashscope-intl.aliyuncs.com/compatible-mode/v1"
DEFAULT_MODEL = "deepseek-v4.1-flash"

try:
    base_url = (os.environ.get("DASHSCOPE_BASE_URL") or "").strip() or DEFAULT_BASE_URL
    model = (os.environ.get("DASHSCOPE_MODEL") or "").strip() or DEFAULT_MODEL

    client = OpenAI(
        api_key=os.environ.get("DASHSCOPE_API_KEY"),
        base_url=base_url,
        timeout=30.0,
    )
    resp = client.chat.completions.create(
        model=model,
        messages=[{"role": "user", "content": "Reply with OK"}],
        max_tokens=150,
        extra_body={"enable_thinking": False},
    )
    print("CONTENT:", repr(resp.choices[0].message.content))
    print("REASONING:", repr(getattr(resp.choices[0].message, "reasoning_content", None)))
except Exception as exc:
    print("ERROR:", type(exc).__name__, exc)