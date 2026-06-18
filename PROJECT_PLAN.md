# MISSION: Accountable Macro-Fund (Band Hackathon - Track 3)

## Objective
Build a Cross-Framework Multi-Agent System using the Band platform. This is a Track 3 (Regulated & High-Stakes Workflows) project. The core differentiation is the integration of tamper-evident provenance principles—similar to ProofFeed infrastructure—into agentic workflows. Agents must not just share text; they must share structured, cryptographically signed context and "Trust Payloads".

## Core Philosophy
We contain the blast radius of LLM hallucinations. In this regulated macro-fund simulation, an action (portfolio rebalancing) can ONLY happen if the preceding agents provide a cryptographically signed chain of evidence (structured trust scores) derived from the real world—and the action itself is bounded by deterministic risk limits and a human sign-off the model cannot override.

## Milestones
1.  **Phase 1:** Setup MCP Server with Tavily API for the Oracle Agent to fetch and format real-time macro data.
2.  **Phase 2:** Build the Analyst Agent to process the Oracle's JSON payload and output risk vectors.
3.  **Phase 3:** Build the Portfolio Agent to execute simulated trades based strictly on Analyst guidelines.
4.  **Phase 4:** Integrate all 3 agents via the Band SDK to demonstrate real agent-to-agent collaboration and state coordination.
