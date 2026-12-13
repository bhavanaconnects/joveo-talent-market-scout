# Talent Market Scout Agent
### Technical Architecture & Design

**1. Architecture**

The Talent Market Scout is a human-in-the-loop AI agent built using Python, LangGraph and LangChain. It transforms a hiring request into an evidence-backed talent market brief using real job postings from the Adzuna API.

The application uses LangGraph's `StateGraph` with a typed `ScoutState` (`TypedDict`) to manage the complete workflow. The state maintains the hiring request, clarification responses, search plan, fetched postings, analysis results, statistics, final brief and execution notes. JSON-serializable state fields and reducers support reliable checkpointing and updates across graph nodes.

The workflow consists of request intake, ambiguity assessment, clarification, search planning, plan approval, posting retrieval, relevance filtering, search broadening, market analysis and report generation. Conditional edges control routing decisions, keeping workflow logic separate from individual node operations.

The Adzuna API is exposed through a LangChain `@tool`, allowing the model to select search queries and title variations. Python handles API validation, deduplication, relevance filtering and statistical calculations. The final report is validated using Pydantic models and generated in both JSON and Markdown formats.

A key architectural decision is separating computation from interpretation: Python calculates all numerical metrics, including posting counts, salary statistics, employer frequencies and skill frequencies. The LLM interprets the evidence and generates narrative insights rather than inventing figures.

**2. Human-in-the-Loop Design**

The agent implements two human approval points using LangGraph's `interrupt()` and `Command(resume=...)`.

- **Clarification:** When a hiring request is ambiguous, the agent pauses and asks 1–3 targeted questions. User responses are merged into the graph state, and the workflow resumes from the same checkpoint.
- **Search plan approval:** Before fetching job postings, the agent presents the proposed search plan for approval, editing or rejection.

A SQLite checkpointer preserves execution state across pauses and application restarts using thread-based execution. Clarification and plan retries are bounded to prevent indefinite loops.

**3. Reliability and Failure Handling**

The system incorporates safeguards for incomplete requests, duplicate postings, insufficient search results, missing salary information, API rate limits, network failures and malformed LLM responses.

Search broadening is limited to two retries. When more than 200 postings are available, LangGraph's `Send` API distributes analysis across parallel batches. Results are subsequently merged and validated.

Gemini is configured as the primary LLM, with local Ollama as a fallback. Pydantic validation, retry mechanisms and structured repair prompts improve output reliability.

The system also distinguishes disclosed salaries from API-predicted estimates. Missing values remain `None` rather than being represented as zero.

**4. Limitations and Future Improvements**

The current implementation has several limitations. Adzuna descriptions are often short, which can lead to understated skill frequencies. Salary insights may rely on a limited number of disclosed salaries. Hiring outlook is based on demand-side indicators rather than actual candidate supply or time-to-hire data. Skill extraction can also vary depending on the model available.

With additional development time, I would introduce additional job data sources, improve skill-extraction accuracy using labelled datasets, calibrate hiring-outlook thresholds against real recruitment outcomes, and strengthen deployment through persistent cloud storage and individual user authentication.

**Conclusion**

The project demonstrates an end-to-end agentic workflow that combines autonomous planning, real-world data retrieval, human oversight and evidence-based reporting. Its design prioritizes traceability, controlled execution, structured outputs and reliable decision support for recruitment workflows.