import tiktoken

# OpenAI o200k tokenizer. Model names like gpt-6-luna are not in tiktoken's table.
_enc = tiktoken.get_encoding("o200k_base")


class TokenizerManager:
    def count_tokens(self, text: str) -> int:
        return len(_enc.encode(text or ""))


tokenizer_manager = TokenizerManager()