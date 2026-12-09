"""Model access: the real Claude client and a scripted fake for tests."""

from forgeline.llm.base import LLM, LLMResponse, ToolUse, block_to_dict

__all__ = ["LLM", "LLMResponse", "ToolUse", "block_to_dict"]
