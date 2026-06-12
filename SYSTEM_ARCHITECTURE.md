# SYSTEM ARCHITECTURE

## Tech Stack
- Python 3.x
- Band SDK (for agent collaboration layer)
- MCP (Model Context Protocol) & Tavily API (for Oracle search)
- Anthropic Claude / OpenAI APIs (for agent reasoning)

## Agent Workflows & Data Structures

### 1. Oracle Agent (The Data Gatherer)
- **Action:** Uses MCP + Tavily to scrape breaking macroeconomic news.
- **Output:** MUST strictly output a structured JSON `Trust Payload` via Band.
- **Example Format:**
  `{"event": "...", "trust_score": 88, "cross_references": 5, "raw_data": "..."}`

### 2. Analyst Agent (The Risk Evaluator)
- **Action:** Receives the `Trust Payload`. 
- **Rule:** If `trust_score` < 70, HALT workflow and emit rejection. If >= 70, analyze the event against macroeconomic literature.
- **Output:** JSON `Risk Payload` via Band.
- **Example Format:**
  `{"market_direction": "Negative", "impacted_sector": "Tech", "justification": "..."}`

### 3. Portfolio Agent (The Executor)
- **Action:** Receives the `Risk Payload` from Analyst.
- **Rule:** Rebalance simulated portfolio based on the data. Max change limit is 20% per transaction.
- **Output:** Final Execution Log, referencing the entire chain of trust from Agent 1 and Agent 2.
