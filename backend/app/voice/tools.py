"""Function declarations exposed to the Gemini Live voice concierge."""
from google.genai import types

S = types.Schema
T = types.Type

FUNCTIONS = [
    types.FunctionDeclaration(
        name="record_consent",
        description="Record the citizen's spoken consent (DPDP) to collect details for filing.",
        parameters=S(type=T.OBJECT, properties={"language": S(type=T.STRING, description="ta | ta-en | hi | hi-en | en")},
                     required=["language"]),
    ),
    types.FunctionDeclaration(
        name="extract_case_entities",
        description="Extract and validate case facts from everything said so far. Call after each new detail or correction.",
        parameters=S(type=T.OBJECT, properties={"note": S(type=T.STRING, description="optional: what just changed")}),
    ),
    types.FunctionDeclaration(
        name="update_case_facts",
        description="Set specific facts the citizen stated explicitly, e.g. after a clear correction.",
        parameters=S(type=T.OBJECT, properties={
            "beneficiary_name": S(type=T.STRING), "hospital": S(type=T.STRING), "package": S(type=T.STRING),
            "claim_amount": S(type=T.NUMBER), "ration_card_number": S(type=T.STRING),
            "annual_family_income": S(type=T.NUMBER), "district": S(type=T.STRING), "state": S(type=T.STRING)}),
    ),
    types.FunctionDeclaration(
        name="check_eligibility",
        description="Run the deterministic scheme rule engine. Returns the decision, cited rule IDs, missing documents.",
        parameters=S(type=T.OBJECT, properties={"scheme": S(type=T.STRING, description="CMCHIS | PMJAY; omit to auto-select")}),
    ),
    types.FunctionDeclaration(
        name="verify_documents",
        description="Check uploaded documents: quality, required set, and name match across documents.",
        parameters=S(type=T.OBJECT, properties={}),
    ),
    types.FunctionDeclaration(
        name="read_back",
        description="Prepare the spoken read-back of key fields before submission. Speak the returned text verbatim.",
        parameters=S(type=T.OBJECT, properties={}),
    ),
    types.FunctionDeclaration(
        name="confirm_read_back",
        description="Record the citizen's answer to the read-back: yes, no, or corrections.",
        parameters=S(type=T.OBJECT, properties={
            "proposal_id": S(type=T.STRING),
            "confirmed": S(type=T.BOOLEAN),
            "corrections": S(type=T.OBJECT, properties={
                "beneficiary_name": S(type=T.STRING), "hospital": S(type=T.STRING), "package": S(type=T.STRING),
                "claim_amount": S(type=T.NUMBER)}),
        }, required=["proposal_id", "confirmed"]),
    ),
    types.FunctionDeclaration(
        name="get_case_status",
        description="Get the current case card (facts, documents, decision, ARN, status).",
        parameters=S(type=T.OBJECT, properties={}),
    ),
]

TOOLS = [types.Tool(function_declarations=FUNCTIONS)]
