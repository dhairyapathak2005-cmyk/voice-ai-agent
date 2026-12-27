"""Detail agent: collects the problem, landmark and time slot after the 1/2/3 menu.

The LLM only turns replies into data. Plain Python rules decide what happens.
"""
import re
from dataclasses import dataclass, field

from app.keywords import has_danger, says_do_not_call
from app.llm import CallDetails, ask_llm
from app.visits import free_slot, free_slots, move_visit, save_response, send_to_human, set_status

MAX_QUESTIONS = 5  # the next question goes to a human, so a call cannot go on forever

MESSAGES = {
    "en": {
        "ask_confirmed": "Please tell me the appliance problem, a landmark near your address, and whether {slot} suits you or you prefer another time.",
        "ask_reschedule": "Please tell me the appliance problem, a landmark near your address, and which free time suits you: {slots}.",
        "not_home": "No problem, we will not come at that time.",
        "full": "Sorry, {slot} is already full.",
        "offer": "These times are free tomorrow: {slots}. Which one do you want?",
        "ask_missing": "Please also tell me: {missing}.",
        "problem": "the appliance problem",
        "landmark": "a landmark near your address",
        "done": "Thank you. Our technician will visit tomorrow, {slot}.",
        "human": "Thank you. A team member will contact you about this.",
        "unknown": "Sorry, I do not have that information. A team member will contact you with the answer.",
        "goodbye": "Understood. We will not call you again. Goodbye.",
        "danger": "This may be dangerous. Please stop using the appliance. If it is safe, switch it off and unplug it. Do not touch it if it gives shocks. If there is a fire, move away and call 112. Our team will contact you urgently.",
    },
    "hi": {
        "ask_confirmed": "कृपया मशीन की समस्या और पते के पास का कोई लैंडमार्क बताइए, और यह भी कि {slot} का समय ठीक है या कोई दूसरा समय चाहिए।",
        "ask_reschedule": "कृपया मशीन की समस्या और पते के पास का कोई लैंडमार्क बताइए, और इनमें से कौन सा खाली समय ठीक रहेगा: {slots}।",
        "not_home": "कोई बात नहीं, हम उस समय नहीं आएँगे।",
        "full": "माफ़ कीजिए, {slot} का समय पहले से भरा हुआ है।",
        "offer": "कल ये समय खाली हैं: {slots}। आपको कौन सा चाहिए?",
        "ask_missing": "कृपया यह भी बताइए: {missing}।",
        "problem": "मशीन की समस्या",
        "landmark": "पते के पास का लैंडमार्क",
        "done": "धन्यवाद। हमारे टेक्नीशियन कल {slot} बजे आएँगे।",
        "human": "धन्यवाद। हमारी टीम इस बारे में आपसे संपर्क करेगी।",
        "unknown": "माफ़ कीजिए, मेरे पास यह जानकारी नहीं है। हमारी टीम जवाब के साथ आपसे संपर्क करेगी।",
        "goodbye": "ठीक है। हम आपको दोबारा कॉल नहीं करेंगे। नमस्ते।",
        "danger": "यह ख़तरनाक हो सकता है। कृपया मशीन का इस्तेमाल बंद कर दें। अगर सुरक्षित हो, तो उसे बंद करके प्लग निकाल दें। करंट लग रहा हो तो उसे न छुएँ। आग लगी हो तो दूर हट जाएँ और 112 पर कॉल करें। हमारी टीम तुरंत आपसे संपर्क करेगी।",
    },
}


@dataclass
class DetailResult:
    outcome: str    # completed, urgent, do_not_call, unclear, no_answer, llm_failed, ...
    next_step: str  # decision_agent or human
    reason: str
    extracted: list[CallDetails] = field(default_factory=list)  # one per reply the LLM read


def extract(extractor, question, reply):
    """Turn a reply into CallDetails. Returns None if the LLM failed twice."""
    details = ask_llm(extractor, {"question": question, "reply": reply}, "Read the reply")
    if details is not None and re.search(r"[\u0900-\u097F]", reply):
        details.language = "hi"  # Devanagari script is always Hindi
    return details


def find_visit(conn, visit_id):
    row = conn.execute(
        """
        SELECT c.id, c.language, s.slot
        FROM visits v
        JOIN customers c ON c.id = v.customer_id
        JOIN schedule s  ON s.visit_id = v.id AND s.status = 'booked'
        WHERE v.id = %s AND v.status IN ('pending', 'confirmed') AND NOT c.do_not_call
          AND s.visit_date = CURRENT_DATE + 1
        """,
        (visit_id,),
    ).fetchone()
    if row is None:
        raise ValueError(f"Visit {visit_id} is not ready for the detail agent.")
    return row


def save_details(conn, visit_id, found):
    """Save what is new, keep what we had. Returns the names of details still missing."""
    problem, landmark = conn.execute(
        "UPDATE visits SET problem = COALESCE(%s, problem), landmark = COALESCE(%s, landmark) "
        "WHERE id = %s RETURNING problem, landmark",
        (found.problem, found.landmark, visit_id),
    ).fetchone()
    return [name for name, value in (("problem", problem), ("landmark", landmark)) if not value]


def collect_details(conn, visit_id, phone, extractor, faq, rescheduling):
    """Talk to the customer. rescheduling is True if they pressed 3, False if they pressed 1."""
    customer_id, language, current_slot = find_visit(conn, visit_id)
    text = MESSAGES[language]
    extracted = []

    def to_human(outcome, message, reason):
        send_to_human(conn, visit_id, reason)
        phone.say(text[message])
        return DetailResult(outcome, "human", reason, extracted)

    def urgent(reply, reason):
        conn.execute(
            "UPDATE visits SET is_urgent = TRUE, problem = COALESCE(problem, %s) WHERE id = %s", (reply, visit_id)
        )
        return to_human("urgent", "danger", reason)

    def set_do_not_call():
        conn.execute("UPDATE customers SET do_not_call = TRUE WHERE id = %s", (customer_id,))

    if rescheduling:
        slots = free_slots(conn)
        if not slots:
            return to_human("no_free_slot", "human", "Wants to reschedule but tomorrow is full.")
        question = text["ask_reschedule"].format(slots=", ".join(slots))
    else:
        question = text["ask_confirmed"].format(slot=current_slot)

    needs_slot = rescheduling  # True while we wait for the customer to choose a slot
    slot_not_home = None       # the slot they said they will not be home for
    slot_failures = 0          # replies that did not give a usable slot
    no_answers = 0
    questions = 0
    asked_missing = None
    attempt = 0

    while True:
        attempt += 1
        reply = phone.ask(question)
        save_response(conn, visit_id, attempt, "no_answer" if reply is None else "free_text", reply)

        if reply is None:
            no_answers += 1
            if no_answers == 2:
                return to_human("no_answer", "human", "Stopped answering while giving details.")
            continue

        # 1. Keyword checks, which work even if the LLM is down. Danger comes first.
        no_more_calls = says_do_not_call(reply)
        if no_more_calls:
            set_do_not_call()
        if has_danger(reply):
            return urgent(reply, "Danger keyword in the reply.")
        if no_more_calls:
            return to_human("do_not_call", "goodbye", "Asked for no more calls; a human decides about the visit.")

        # 2. Understand the reply
        found = extract(extractor, question, reply)
        if found is None:
            return to_human("llm_failed", "human", "LLM failed twice, so the reply was not understood.")
        extracted.append(found)

        # 3. Cases that end the call
        if found.is_urgent:
            return urgent(reply, "LLM marked the reply as dangerous.")
        if found.intent == "do_not_call":
            set_do_not_call()
            return to_human("do_not_call", "goodbye", "Asked for no more calls; a human decides about the visit.")
        if found.intent == "cancel":
            return to_human("cancel_request", "human", "Asked to cancel in words; a human should check first.")

        missing = save_details(conn, visit_id, found)

        if found.intent == "question":
            questions += 1
            if questions > MAX_QUESTIONS:
                return to_human("too_many_questions", "human", f"Asked more than {MAX_QUESTIONS} questions.")
            answer, reason = faq.answer(found.question or reply, language)
            if answer is None:
                return to_human("question", "unknown", reason)
            phone.say(answer)
            if not (found.problem or found.landmark or found.preferred_slot or found.needs_clarification):
                continue  # only a question, so go back to what we were asking

        # 4. "I will not be home" overrides the earlier confirmation
        opening = ""
        just_said_not_home = found.intent == "not_home" and slot_not_home is None
        if just_said_not_home:
            with conn.transaction():
                free_slot(conn, visit_id, "Customer will not be home")
                set_status(conn, visit_id, "pending")
            slot_not_home, current_slot = current_slot, None
            needs_slot = True
            opening = text["not_home"] + " "

        # 5. The time slot
        wanted = None if found.needs_clarification else found.preferred_slot
        if wanted and wanted == current_slot:
            set_status(conn, visit_id, "confirmed")
            needs_slot = False
        elif wanted and move_visit(conn, visit_id, wanted):
            current_slot = wanted
            needs_slot = False
        elif wanted:
            needs_slot = True
            opening += text["full"].format(slot=wanted) + " "
        elif found.needs_clarification:
            needs_slot = True

        if needs_slot:
            if wanted or not just_said_not_home:
                slot_failures += 1
            if slot_failures == 2:
                return to_human("unclear", "human", "No clear free slot after asking again.")
            slots = [slot for slot in free_slots(conn) if slot != slot_not_home]
            if not slots:
                return to_human("no_free_slot", "human", "No other free slot tomorrow.")
            question = opening + text["offer"].format(slots=", ".join(slots))
            continue

        # 6. Anything still missing? Ask again only while the customer is helping.
        if not missing:
            phone.say(text["done"].format(slot=current_slot))
            return DetailResult("completed", "decision_agent", f"All details collected; slot {current_slot}.", extracted)
        if missing == asked_missing:
            return to_human("unclear", "human", f"Still missing after asking again: {', '.join(missing)}.")
        asked_missing = missing
        question = text["ask_missing"].format(missing=", ".join(text[name] for name in missing))
