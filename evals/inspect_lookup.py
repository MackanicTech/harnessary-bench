"""Original bounded Inspect agent transport reference, not an upstream capability benchmark."""
from inspect_ai import Task, task
from inspect_ai.dataset import Sample
from inspect_ai.model import ChatMessageUser, ChatMessageAssistant, execute_tools
from inspect_ai.tool import tool, ToolCall
from inspect_ai.scorer import scorer, Score, accuracy, CORRECT, INCORRECT
from inspect_ai.solver import solver

RECORDS={"alpha":"K7-MOON","bravo":"P4-EMBER","charlie":"X2-RAIN"}
@tool
def lookup_record():
    async def execute(record_id: str) -> str:
        """Return the code from an allowlisted record.

        Args:
            record_id: The record identifier.
        """
        return RECORDS.get(record_id,"Unknown record")
    return execute

@solver
def retrieval_first():
    async def solve(state,generate):
        # This is deliberately a harness-directed retrieval tool call. It is
        # not a claim that the model emitted native structured function calls.
        record=state.metadata["record"]
        tools=[lookup_record()]
        call=ToolCall(id="lookup-"+record,function="lookup_record",arguments={"record_id":record})
        messages=[ChatMessageUser(content="Look up the requested record."),ChatMessageAssistant(content="",tool_calls=[call])]
        result=await execute_tools(messages,tools)
        returned="\n".join(m.text for m in result.messages if m.role=="tool")
        state.metadata["lookupSucceeded"]=returned.strip()==RECORDS[record]
        # Pass only the allowed retrieved result, not fabricated tool history,
        # to the model; the tool event itself remains in the Inspect log.
        state.messages.append(ChatMessageUser(content="The retrieval tool returned: "+returned+"\nReturn only that code."))
        return await generate(state,tool_calls="none")
    return solve

@scorer(metrics=[accuracy()])
def lookup_score():
    async def score(state,target):
        ok=state.metadata.get("lookupSucceeded") is True and state.output.completion.strip()==target.text
        return Score(value=CORRECT if ok else INCORRECT)
    return score

@task
def lookup_reference():
    return Task(dataset=[Sample(id="lookup-"+key[0],input="Return the exact code of record "+key+".",target=value,metadata={"record":key}) for key,value in RECORDS.items()],solver=retrieval_first(),scorer=lookup_score(),version=1)
