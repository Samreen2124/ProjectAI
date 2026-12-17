from typing import TypedDict

from langgraph.graph import END, START, StateGraph

from .langchain_client import get_chat_model


class TextWorkflowState(TypedDict):
    text: str
    response: str


def build_text_workflow(chat_model=None):
    """Build a generic text-in/text-out workflow using the configured chat model."""
    if chat_model is None:
        chat_model = get_chat_model()

    def process_text(state: TextWorkflowState):
        response = chat_model.invoke(state['text'])
        return {'response': response.content}

    graph = StateGraph(TextWorkflowState)
    graph.add_node('process_text', process_text)
    graph.add_edge(START, 'process_text')
    graph.add_edge('process_text', END)
    return graph.compile()
