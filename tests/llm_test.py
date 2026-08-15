from langchain_openai import ChatOpenAI
from langchain_core.messages import HumanMessage, SystemMessage

from src.config.settings import settings


model = ChatOpenAI(
    model=settings.MODEL_SMALL,
    api_key=settings.OPENAI_API_KEY,
    timeout=60,
)
messages = [
    (
        "system",
        "You are a helpful assistant.",
    ),
    (
        "human",
        "How to develop an Agentic AI Application?",
    ),
]
ai_msg = model.invoke(messages)
ai_msg.response_metadata['usage']

# Replace your broken print statement with this:
if ai_msg.usage_metadata:
    print("Tokens used:", ai_msg.usage_metadata.get("total_tokens"))
    print("Input tokens:", ai_msg.usage_metadata.get("input_tokens"))
    print("Output tokens:", ai_msg.usage_metadata.get("output_tokens"))
