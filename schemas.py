"""LLM 이 채울 칸(구조화 출력). 키 이름은 원본 서비스의 출력 스키마와 같다."""
from typing import Literal

from pydantic import BaseModel

Tag = Literal["확인", "추정", "미확인"]
Verdict = Literal["Agent 수행", "Agent 준비 + 사람 결정", "AI 보조", "사람 수행"]
Source = Literal["입력 근거", "참고 문서", "AI 제안", "TBD"]


# ── STEP 2 업무 분석 ──
class Finding(BaseModel):
    content: str
    tag: Tag
    evidence: str
    source_doc: str


class AsIsStep(BaseModel):
    order: int
    step: str
    actor: str
    system: str
    tag: Tag
    evidence: str
    source_doc: str


class ReferenceFinding(BaseModel):
    type: Literal["규정 근거", "요청과 차이", "개선 제약", "문서 미비"]
    doc: str
    content: str


class AnalysisQuestion(BaseModel):
    id: str
    category: str
    question: str


class Analysis(BaseModel):
    summary: str
    task_purpose: Finding
    as_is: list[AsIsStep]
    problems: list[Finding]
    goals: list[Finding]
    expected_effects: list[Finding]
    reference_findings: list[ReferenceFinding]
    confirmed_categories: list[str]
    questions: list[AnalysisQuestion]
    unconfirmed: list[str]
    analysis_basis: str


# ── STEP 3 적합성 판정 (등급은 여기 없다. 코드가 계산한다) ──
class Unit(BaseModel):
    no: int
    name: str
    trigger: str
    inputs: str
    input_form: Literal["디지털 정형", "디지털 비정형", "종이·구두", "혼합", "미확인"]
    outputs: str
    decision_type: Literal["단순 처리", "규칙 기반 판단", "경험·재량 판단", "책임 있는 의사결정"]
    systems: str
    actor: str
    exceptions: str
    status: Tag
    evidence: str
    hard_stop_hint: bool
    hard_stop_reason: str
    verdict: Verdict
    verdict_reason: str


class Score(BaseModel):
    unit: int
    code: Literal["C1", "C2", "C3", "C4", "C5", "C6", "C7", "C8"]
    score: int
    status: Tag
    rationale: str
    evidence: str


class HitlPoint(BaseModel):
    task: str
    approver: str
    reason: str


class Question(BaseModel):
    question: str
    reason: str


class Assessment(BaseModel):
    agent_name: str
    units: list[Unit]
    scores: list[Score]
    hitl_points: list[HitlPoint]
    risks: list[str]
    preconditions: list[str]
    alternatives: list[str]
    expected_benefit: str
    questions: list[Question]


# ── STEP 4 PRD (15개 섹션) ──
class Item(BaseModel):
    text: str
    source: Source


class Overview(BaseModel):
    purpose: str
    background: str
    expected_effects: list[Item]


class Scope(BaseModel):
    in_scope: list[Item]
    out_of_scope: list[Item]


class Stakeholder(BaseModel):
    role: str
    responsibility: str
    source: Source


class RoleSplit(BaseModel):
    task: str
    owner: Verdict
    agent_does: str
    human_does: str


class ApprovalGate(BaseModel):
    gate: str
    approver: str
    timing: str
    target: str


class FlowStep(BaseModel):
    order: int
    step: str
    actor: Literal["Agent", "사람", "Agent + 사람", "시스템"]
    human_check: bool


class Requirement(BaseModel):
    id: str
    title: str
    description: str
    acceptance_criteria: list[str]
    priority: Literal["Must", "Should", "Could"]
    source: Source


class Tool(BaseModel):
    name: str
    purpose: str
    access: Literal["읽기", "쓰기", "읽기/쓰기"]
    source: Source


class DataItem(BaseModel):
    name: str
    direction: Literal["입력", "출력", "입출력"]
    format: str
    sensitive: Literal["예", "아니오", "TBD"]
    retention: str


class AgentRole(BaseModel):
    name: str
    role: str
    skills: list[str]


class Architecture(BaseModel):
    structure: str
    pattern: Literal["pipeline", "fan_out_fan_in", "expert_pool", "generate_verify", "supervisor", "hierarchical_delegation"]
    pattern_rationale: str
    agents: list[AgentRole]
    data_flow: str
    model: str
    framework: str
    memory_state: str
    rationale: str


class ExceptionCase(BaseModel):
    case: str
    handling: str
    escalate_to: str


class Evaluation(BaseModel):
    kpis: list[Item]
    test_scenarios: list[Item]


class RolloutPhase(BaseModel):
    phase: str
    description: str
    exit_criteria: str


class Tbd(BaseModel):
    item: str
    question: str


class Prd(BaseModel):
    title: str
    agent_name: str
    one_liner: str
    overview: Overview
    scope: Scope
    stakeholders: list[Stakeholder]
    role_split: list[RoleSplit]
    approval_gates: list[ApprovalGate]
    to_be_flow: list[FlowStep]
    functional_requirements: list[Requirement]
    tools: list[Tool]
    data: list[DataItem]
    architecture: Architecture
    guardrails: list[Item]
    exceptions: list[ExceptionCase]
    nfr: list[Item]
    evaluation: Evaluation
    rollout: list[RolloutPhase]
    risks: list[Item]
    tbd: list[Tbd]
