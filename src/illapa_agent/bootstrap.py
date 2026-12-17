 from langchain_openai import ChatOpenAI
from langchain.agents import create_agent
from langchain_core.utils.uuid import uuid7
from langgraph.checkpoint.memory import InMemorySaver

model = ChatOpenAI(
    model="gpt-6.1-terra",              # un modelo que tu plan de Codex permita
    base_url="http://127.0.0.1:10531/v1",
    api_key="xd",
)

agent = create_agent(model=model,     checkpointer=InMemorySaver())

config = {"configurable": {"thread_id": str(uuid7())}}

result = agent.invoke({"messages": [{"role": "user", "content": "Hola soy josue"}]}, config=config)

print(result["messages"][-1].content)

result = agent.invoke(
    {"messages": [{"role": "user", "content": "como me llamo"}]},
    config=config,
)
print(result["messages"][-1].content)


