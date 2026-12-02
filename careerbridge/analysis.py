"""Deterministic, auditable evidence matching and transcript-only practice rubric."""
import re

from .models import Citation, Claim, Coaching, Criterion, Gap, Rating, Report, Source

SKILLS = {
    "SQL": r"\b(?:sql|postgresql|sqlite|mysql|bigquery)\b",
    "Python": r"\b(?:python|pandas|numpy)\b",
    "Tableau": r"\btableau\b",
    "Power BI": r"\bpower\s?bi\b",
    "Excel": r"\b(?:excel|pivot table|power query)\b",
    "Statistics": r"\b(?:statistics|statistical|a/b test(?:ing)?|hypothesis test(?:ing)?)\b",
    "Machine learning": r"\b(?:machine learning|scikit-learn|classification model|predictive model)\b",
    "Data cleaning": r"\b(?:data cleaning|cleaned|deduplicat\w+|missing values)\b",
    "Data visualization": r"\b(?:data visuali[sz]ation|dashboards?|chart(?:s|ing)?)\b",
    "Communication": r"\b(?:communication|stakeholder\w*|present(?:ation|ed|ing))\b",
    "Git": r"\bgit(?:hub)?\b",
    "R": r"\b(?:tidyverse|ggplot2)\b|(?<!\w)R(?=\s+(?:programming|language)\b)",
}
SKILLS = {skill: re.compile(pattern, re.I if skill != "R" else 0) for skill, pattern in SKILLS.items()}
METHODS = re.compile(
    r"\b(?:built|created|wrote|used|cleaned|joined|queried|validated|tested|deduplicat\w+|"
    r"aggregat\w+|select|group by|pivot|implemented|trained|visualized|compared|shipped|published|calculated|presented)\b", re.I
)
NEGATED = re.compile(r"\b(?:not|never|without|lack\w*|planned|plan to|(?<!machine )learning|want to|"
                     r"would|could|need to|needs to|yet to|instead of|nor|no)\b|n['’]t\b", re.I)
JUNIOR = re.compile(r"(?im)^\s*(?:name|pronouns?|gender|age|date of birth|dob|caste|religion|"
                    r"nationality|ethnicity|race|marital status|address|location|region|accent|appearance|"
                    r"disability|photo|email|phone|mobile)\s*[:=].*$")
CONTACT = re.compile(r"\b[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}\b|(?<!\w)\+?\d[\d .()-]{7,}\d(?!\w)")
SEGMENTS = re.compile(r"[^\r\n.!?;]+(?:[.!?;](?!\S)|(?=\r?\n|$)|(?=\S))")
CONTEXT = r"\b(?:project|team|users?|stakeholders?|dataset|retail|customers?|traffic|orders?|system)\b"
GOAL = r"\b(?:goal|task|objective|needed|aim|wanted|asked)\b"
RESULT = r"\b(?:as a result|result\w*|outcome|reduced|improved|increased|saved|found|learned|cut)\b"
ACTION = r"\b(?:wrote|built|tested|implemented|analy[sz]ed|compared|validated|cleaned|joined|"
ACTION += r"designed|created|published|checked|measured|interviewed|deployed|debugged|led|used)\b"
PERSONAL = r"\bI\s+(?:personally\s+)?"
QUANTITY = r"\b\d+(?:[,.]\d+)*\s*(?:%|rows?|records?|orders?|users?|minutes?|hours?|days?|weeks?|"
QUANTITY += r"seconds?|tests?|sources?|files?|points?|stores?|teams?|customers?)\b|\b\d+(?:\.\d+)?%"


def redact(text: str) -> str:
    return CONTACT.sub("[contact removed]", JUNIOR.sub("", text)).strip()


def excerpts(source: Source, pattern: re.Pattern[str], positive: bool = False) -> list[Citation]:
    hits = []
    for match in SEGMENTS.finditer(source.text):
        quote = match.group().strip()
        if len(quote) > 500:
            # Bound each quote around its first relevant match while retaining an exact source span.
            first = pattern.search(quote)
            if not first:
                continue
            quote = quote[max(0, first.start() - 170):max(0, first.start() - 170) + 490].strip()
        if quote and pattern.search(quote) and (not positive or not NEGATED.search(quote)):
            start = source.text.find(quote, match.start(), match.end())
            hits.append(Citation(source=source.id, start=start, end=start + len(quote), quote=quote))
    return hits


def evidence_for(projects: list[Source], pattern: re.Pattern[str]) -> tuple[bool, list[Citation]]:
    strong, weak = [], []
    for source in projects:
        for cite in excerpts(source, pattern, positive=True):
            (strong if source.confirmed and METHODS.search(cite.quote) else weak).append(cite)
    return bool(strong), (strong + weak)[:3]


def rubric_for(transcript: Source, question: str, related: set[str]) -> list[Criterion]:
    skills = "|".join(SKILLS[x].pattern for x in sorted(related)) or r"\b(?:method|tool|analysis|dataset|code)\b"
    prompt_words = re.findall(r"[a-z]{4,}", question.casefold())
    stop = {"tell", "about", "what", "where", "when", "were", "with", "your", "youre", "you", "that",
            "which", "have", "this", "describe", "would", "could", "proud", "give", "example", "specific"}
    topic = sorted(set(prompt_words) - stop)
    relevance = r"\b(?:" + "|".join(re.escape(word) + r"\w*" for word in topic) + r")\b" if topic else CONTEXT
    personal_action = PERSONAL + ACTION.replace(r"\b", "", 1)
    groups = [
        ("Structure", "Tell the story in order, from the situation and goal through your action and result.", [
            ("Names the situation", CONTEXT), ("States the goal", GOAL),
            ("Describes an action", ACTION), ("Finishes with an outcome", RESULT),
        ]),
        ("Specificity", "Add a concrete method, a measured quantity, a check, and a comparison.", [
            ("Names a role-related method or tool", skills), ("Gives a quantity with a unit", QUANTITY),
            ("Describes a validation step", r"\b(?:validated|verified|checked|tested|reconciled|spot-checked)\b"),
            ("Gives a comparison or baseline", r"\b(?:baseline|before|compared|versus|from\s+\d.+?\bto\s+\d)\b"),
        ]),
        ("Relevance", "Tie one action and its result directly to the question and target role.", [
            ("Addresses the prompt topic", relevance), ("Names a role-related skill", skills),
            ("Explains the reason for an action", r"\b(?:because|so that|in order to|to (?:answer|measure|find|reduce|identify))\b"),
            ("Connects the work to a user or decision", r"\b(?:manager\w*|stakeholder\w*|decision\w*|customer\w*|user\w*)\b"),
        ]),
        ("Individual contribution", "Say what you owned, the choice you made, and where others contributed.", [
            ("Uses first person for a concrete action", personal_action),
            ("States an owned responsibility", PERSONAL + r"(?:owned|led|was responsible for|handled|took ownership)\b"),
            ("Describes a personal decision", PERSONAL + r"(?:chose|decided|opted|prioritized|selected)\b"),
            ("Distinguishes team or teammate contributions", r"\b(?:teammates?|team|others|colleagues?)\s+(?:handled|built|wrote|designed|owned|reviewed|prepared|validated|created|presented)\b"),
        ]),
    ]
    criteria = []
    for name, next_step, checks in groups:
        met, missing, quotes = [], [], {}
        cursor = 0
        for label, pattern in checks:
            hits = excerpts(transcript, re.compile(pattern, re.I), positive=True)
            if name == "Structure":
                hits = [hit for hit in hits if hit.start >= cursor]
            if hits:
                hit = hits[0]
                met.append(label)
                quotes[hit.start] = hit
                if name == "Structure":
                    cursor = hit.start
            else:
                missing.append(label)
        criteria.append(Criterion(name=name, score=len(met), met=met, missing=missing,
                                   next_step=next_step, evidence=[quotes[key] for key in sorted(quotes)]))
    return criteria


def analyze(sources: list[Source], question: str) -> Report:
    resume = next(s for s in sources if s.kind == "resume")
    job = next(s for s in sources if s.kind == "job")
    transcript = next(s for s in sources if s.kind == "transcript")
    projects = [s for s in sources if s.kind == "project"]
    claims, gaps = [], []
    for skill, pattern in SKILLS.items():
        resume_hits = excerpts(resume, pattern, positive=True)
        job_hits = excerpts(job, pattern, positive=True)
        strong, citations = evidence_for(projects, pattern)
        rating = Rating.supported if strong else Rating.weak if citations else Rating.unsupported
        if resume_hits:
            claims.append(Claim(skill=skill, resume=resume_hits[0], rating=rating, evidence=citations, reason={
                Rating.supported: "A project excerpt links the skill to a concrete action or artifact.",
                Rating.weak: "The excerpt mentions the skill. Confirm it against the screenshot or supply a clearer record of how it was used.",
                Rating.unsupported: "The submitted project excerpts provide no corroborating evidence for this claim."
            }[rating]))
        if job_hits:
            status = "Demonstrated" if strong else "Needs evidence" if citations or resume_hits else "Missing"
            gaps.append(Gap(skill=skill, status=status, requirement=job_hits[0], evidence=citations))
    rubric = rubric_for(transcript, question, {gap.skill for gap in gaps})
    weakest = min(rubric, key=lambda row: row.score)
    gap_skill = next((gap.skill for gap in gaps if gap.status != "Demonstrated"), None)
    claim_skill = next((claim.skill for claim in claims if claim.rating != Rating.supported), None)
    plan = [weakest.next_step]
    if gap_skill:
        plan.append(f"Build a small {gap_skill} example, save an artifact that shows the method, and explain the result.")
    if claim_skill:
        plan.append(f"Attach stronger {claim_skill} project evidence or narrow the resume claim to your documented contribution.")
    plan.append("Record another answer and compare the four rubric dimensions against this attempt.")
    questions = [
        "What problem did the project solve, and how did you know the work was finished?",
        f"How did you use {gap_skill or 'a role-related skill'} to answer a concrete project question?",
        "Which part did you personally own, and what did your teammates handle?",
        "How did you check the result, and what comparison or baseline did you use?",
        "What would you change if you repeated the project with the same constraints?",
    ]
    report = Report(sources=sources, claims=claims, gaps=gaps, rubric=rubric,
                    coaching=Coaching(plan=plan, questions=questions))
    validate_report(report)
    return report


def validate_report(report: Report) -> None:
    sources = {source.id: source for source in report.sources}
    groups = [(claim.resume, "resume") for claim in report.claims]
    groups += [(gap.requirement, "job") for gap in report.gaps]
    groups += [(cite, "project") for item in [*report.claims, *report.gaps] for cite in item.evidence]
    groups += [(cite, "transcript") for row in report.rubric for cite in row.evidence]
    for cite, kind in groups:
        source = sources.get(cite.source)
        if (source is None or source.kind != kind or not 0 <= cite.start < cite.end <= len(source.text)
                or source.text[cite.start:cite.end] != cite.quote):
            raise ValueError("A report citation does not match its source and offsets.")
