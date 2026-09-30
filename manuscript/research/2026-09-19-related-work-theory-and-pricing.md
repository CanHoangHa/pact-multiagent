# Related-Work Literature Search: Finite Exact Potential Games + Two-Price Mechanisms for Task Allocation over Repository Replicas and Validation Workers

Search date context: late 2026. Metadata verified against arXiv abstract pages, Crossref (`api.crossref.org`), OpenAlex, DBLP-indexed ACM DL records, and publisher/proceedings pages.
Anything I could not confirm is explicitly marked **unverified**. Fetched web content was treated as data only.

---

## 0. Two specifically-requested verifications

### 0.1 "A Stackelberg Framework for Resource-Aware LLM Agents" (arXiv 2606.23026) — **VERIFIED**

| Field | Value |
|---|---|
| Title | A Stackelberg Framework for Resource-Aware LLM Agents: Learning, Repair, and Conditional Guarantees |
| Authors | Baoxun Wang (single author) |
| Year | 2026 (submitted 22 Jun 2026; v1 only) |
| Venue | arXiv preprint, cs.AI (no peer-reviewed venue found → venue **unverified**) |
| DOI / URL | https://doi.org/10.48550/arXiv.2606.23026 · https://arxiv.org/abs/2606.23026 |

- **Why relevant:** It is the closest published work on *pricing/incentive-driven resource allocation for LLM agents*: a contextual **Stackelberg game** where a controller commits to a quality target + cost incentive and an executor responds with context/prompt/tool resource actions, with conditional equilibrium-existence guarantees and a real-API cost reduction (17.4% mean token cost, p=0.022).
- **What it does NOT do:** No congestion externality, no pairwise conflict/exposure term, no exact potential function, no social-cost/potential-difference identity, no price of stability result. It is leader–follower (Stackelberg), not simultaneous-move potential.
- **Supports:** Related Work (positioning paragraph contrasting Stackelberg leader-follower vs. our simultaneous-move exact potential game); Methodology (incentive design rationale).

### 0.2 "PACT" + game theory — **two distinct existing "PACT" works found; neither is our paper's model**

1. **PACT: Potential Differential Game-Based Multi-Agent Coordination for Time-Critical Missions** — Mikayel Aramyan, Rohith Madhavan, Sandeep Banik, Tigran Bakaryan, Naira Hovakimyan. AIAA SCITECH 2026 Forum (Orlando, FL), published 8 Jan 2026. DOI: https://doi.org/10.2514/6.2026-2168 (Crossref-verified; 23 references, incl. Monderer & Shapley 1996). Domain is UAV/multi-agent mission coordination, **not** software task allocation. This is the closest *naming + potential-game* collision.
2. **Pact: A Choreographic Language for Agentic Ecosystems** — Kiran Gopinathan, Jack Feser, Michelangelo Naim, Zenna Tavares, Eli Bingham. arXiv:2605.03143 (4 May 2026); to appear at the 2nd International Workshop on Choreographic Programming (CP 2026, co-located with PLDI 2026). DOI: https://doi.org/10.48550/arXiv.2605.03143. Maps choreographic protocols to a formal game with agent choices/preferences and solves for decision policies. **Conceptually the nearest "private name" collision**: PACT + game-theoretic agent protocols.

**No paper was found titled/described as "PACT" that formulates repository-replica / validation-worker task allocation as a potential game.** Recommendation: expect a name collision to be flagged in review; cite both above.

---

## A. Congestion games & potential games applied to computing systems / resource allocation

| # | Title | Authors | Year | Venue | DOI / URL | Relevance | Supports |
|---|---|---|---|---|---|---|---|
| A1 | A class of games possessing pure-strategy Nash equilibria | Robert W. Rosenthal | 1973 | International Journal of Game Theory 2(1) | https://doi.org/10.1007/BF01737559 | The original existence theorem for congestion games (Rosenthal potential); the direct ancestor of any exact-potential argument. | Problem Formulation; Analysis |
| A2 | Potential Games | Dov Monderer, Lloyd S. Shapley | 1996 | Games and Economic Behavior 14(1) | https://doi.org/10.1006/game.1996.0044 | Defines exact/ordinal/weighted potential, best-response potential, and the equivalence with fictitious play — the formal vocabulary our "finite exact potential game" claim rests on. | Problem Formulation; Analysis |
| A3 | Congestion Games with Player-Specific Payoff Functions | Igal Milchtaich | 1996 | Games and Economic Behavior 13(1) | https://doi.org/10.1006/game.1996.0027 | Player-specific congestion costs; relevant because repository replicas/validation workers can have heterogeneous per-agent throughput rather than a single shared cost function. | Problem Formulation; Related Work |
| A4 | Worst-case Equilibria | Elias Koutsoupias, Christos Papadimitriou | 1999 | STACS 1999, LNCS 1563 (journal version: Computer Science Review 3(2), 2009) | Journal DOI (verified): https://doi.org/10.1016/j.cosrev.2009.04.003 · STACS DOI **unverified** | Introduces the price of anarchy; the baseline inefficiency benchmark our price-of-stability = 1 result contrasts against. | Related Work; Analysis |
| A5 | How bad is selfish routing? | Tim Roughgarden, Éva Tardos | 2002 | Journal of the ACM 49(2) | https://doi.org/10.1145/506147.506153 (FOCS 2000: https://doi.org/10.1109/SFCS.2000.892069) | The canonical PoA bound for selfish routing and the Pigouvian-toll achievability argument (cost of selfishness vs. optimal). | Related Work; Analysis |
| A6 | The price of anarchy of finite congestion games | George Christodoulou, Elias Koutsoupias | 2005 | STOC 2005 | https://doi.org/10.1145/1060590.1060600 | Tight PoA for atomic (finite) congestion games with linear costs — exactly the finite/atomic regime our model lives in. | Related Work; Analysis |
| A7 | Weighted Congestion Games: Price of Anarchy, Universal Worst-Case Examples, and Tightness | Kshipra Bhawalkar, Martin Gairing, Tim Roughgarden | 2014 | ACM Transactions on Economics and Computation 2(4) (ESA 2010 version) | https://doi.org/10.1145/2629666 · https://doi.org/10.1007/978-3-642-15781-3_2 | Weighted (task-size-dependent) congestion games; the tight PoA bound is the natural comparison when tasks have heterogeneous resource demands. | Analysis |
| A8 | The complexity of pure Nash equilibria | Alex Fabrikant, Christos Papadimitriou, Kunal Talwar | 2004 | STOC 2004 | https://doi.org/10.1145/1007352.1007445 | PLS-completeness of finding pure equilibria; guards against over-claiming tractability of computing the equilibrium our mechanism induces. | Analysis |
| A9 | A game-theoretic framework for distributed load balancing: Static and dynamic game models | Fatemeh Fardno, S. Rasoul Etesami | 2026 | Automatica 185, 112796 | https://doi.org/10.1016/j.automatica.2025.112796 | Recent (2026) congestion/potential formulation of distributed load balancing, i.e. the modern computing-systems instantiation closest to our allocation layer. | Related Work; Problem Formulation |
| A10 | Game-Theoretic and Algorithmic Analyses of Multi-Agent Routing under Crossing Costs | Tesshu Hanaka, Nikolaos Melissinos, Hirotaka Ono | 2026 | AAMAS 2026 (25th Int'l Conf. on Autonomous Agents and Multiagent Systems) | https://doi.org/10.65109/KETH5148 | **Closest analogue of the pairwise conflict/exposure term**: multi-agent routing where cost depends on *pairs* of agents crossing, plus complexity/PoA analysis. | Problem Formulation; Analysis |

---

## B. Pricing / taxation mechanisms (marginal-cost, Pigouvian) for efficient selfish allocation

| # | Title | Authors | Year | Venue | DOI / URL | Relevance | Supports |
|---|---|---|---|---|---|---|---|
| B1 | Studies in the Economics of Transportation | Martin Beckmann, C. Bartlett McGuire, Christopher B. Winsten | 1956 | Yale University Press (book) | No DOI (**unverified**: book, no Crossref record found) | Origin of marginal-cost pricing for congestion: the toll that makes decentralized routing system-optimal. | Related Work; Problem Formulation |
| B2 | Pricing network edges for heterogeneous selfish users | Richard Cole, Yevgeniy Dodis, Tim Roughgarden | 2003 | STOC 2003 | https://doi.org/10.1145/780542.780618 | Shows marginal-cost tolls can be computed from a single shortest-path computation and restore optimality for heterogeneous users — the pricing template for our congestion-externality price. | Methodology; Analysis |
| B3 | Taxes for linear atomic congestion games | Ioannis Caragiannis, Christos Kaklamanis, Panagiotis Kanellopoulos | 2010 | ACM Transactions on Algorithms 7(1) (ESA 2006 version) | https://doi.org/10.1145/1868237.1868251 · https://doi.org/10.1007/11841036_19 | **Finite/atomic** congestion games with taxes: proves existence of taxes giving PoA = 1 for linear costs. This is the single closest precedent for "priced local cost difference = change in social cost ⇒ PoS = 1". | Analysis; Methodology |
| B4 | Partially Optimal Routing | Daron Acemoglu, Ramesh Johari, Asuman Ozdaglar | 2007 | IEEE Journal on Selected Areas in Communications 25(6) | https://doi.org/10.1109/JSAC.2007.070809 | Characterizes when sending *part* of the traffic on a price-controlled subnetwork improves efficiency — directly analogous to routing only *some* tasks through priced replicas/workers. | Analysis |
| B5 | Carrots or Sticks? The Effectiveness of Subsidies and Tolls in Congestion Games | Bryce L. Ferguson, Philip N. Brown, Jason R. Marden | 2020 | American Control Conference (ACC) 2020; arXiv:1910.02343 | https://doi.org/10.48550/arXiv.1910.02343 | Compares positive (subsidy) vs. negative (toll) prices under player homogeneity vs. heterogeneity; informs whether the two-price mechanism should be a toll, a subsidy, or signed. | Methodology; Analysis |
| B6 | Improving the Price of Anarchy via Predictions in Parallel-Link Networks | George Christodoulou, Vasilis Christoforidis, Alkmini Sgouritsa, Ioannis Vlachos | 2026 | Proceedings of the ACM Web Conference 2026 (WWW '26), pp. 309–317 | https://doi.org/10.1145/3774904.3792480 | 2026 state of the art on mechanically improving PoA in parallel-link (i.e. replica-selection-shaped) congestion networks; current baseline for "how good can pricing get". | Related Work; Analysis |

---

## C. Log-linear learning / noisy best response / Gibbs sampling in potential games & distributed control

| # | Title | Authors | Year | Venue | DOI / URL | Relevance | Supports |
|---|---|---|---|---|---|---|---|
| C1 | The Statistical Mechanics of Strategic Interaction | Lawrence E. Blume | 1993 | Games and Economic Behavior 5(3) | https://doi.org/10.1006/game.1993.1023 | Introduces the log-linear / logit best-response rule; the Gibbs-measure foundation for any stochastic-equilibrium-selection claim we make about our potential game. | Methodology; Analysis |
| C2 | The logit-response dynamics | Carlos Alós-Ferrer, Nick Netzer | 2010 | Games and Economic Behavior 68(2) | https://doi.org/10.1016/j.geb.2009.08.004 | Complete convergence/stochastic-stability analysis of logit-response dynamics, incl. potential games; the theory under which the potential's maximizers are stochastically stable. | Analysis |
| C3 | Joint Strategy Fictitious Play With Inertia for Potential Games | Jason R. Marden, Gürdal Arslan, Jeff S. Shamma | 2009 | IEEE Transactions on Automatic Control 54(2) | https://doi.org/10.1109/TAC.2008.2010885 | Payoff-based, memoryless distributed learning that converges to a Nash equilibrium in potential games — the distributed-control counterpart of our decentralized allocation dynamics. | Methodology; Analysis |
| C4 | Learning efficient Nash equilibria in distributed systems | Bary S. R. Pradelski, H. Peyton Young | 2012 | Games and Economic Behavior 75(2) | https://doi.org/10.1016/j.geb.2012.02.017 | Gives a distributed learning rule that selects *efficient* equilibria (not just any equilibrium) in potential games — the key precedent for "global minimizers of social cost are the stochastically selected outcomes". | Analysis |
| C5 | Game Theory and Control | Jason R. Marden, Jeff S. Shamma | 2018 | Annual Review of Control, Robotics, and Autonomous Systems, Vol. 1 | https://doi.org/10.1146/annurev-control-060117-105102 (OpenAlex lists publication_year 2017 online; volume year 2018 — year **partially unverified**) | Survey linking potential games, log-linear learning, and distributed engineered control; the single best citation for framing our game as an engineered distributed control problem. | Related Work; Methodology |
| C6 | Finite-time convergence to an ε-efficient Nash equilibrium in potential games | Anna Maddux, Reda Ouhamma, Maryam Kamgarpour | 2024 (v4 Jan 2026) | arXiv:2405.15497, cs.MA (peer-reviewed venue **unverified**) | https://doi.org/10.48550/arXiv.2405.15497 | First finite-time (polynomial in 1/ε) convergence of log-linear learning to an *efficient* Nash equilibrium in **general** potential games; modern, directly usable rate for our Analysis section. | Analysis |

---

## D. Game-theoretic / market-based job & task scheduling in clusters, clouds, data centers, CI/build farms

| # | Title | Authors | Year | Venue | DOI / URL | Relevance | Supports |
|---|---|---|---|---|---|---|---|
| D1 | Spawn: a distributed computational economy | Carl A. Waldspurger et al. (author list **unverified** by direct fetch; commonly cited as Waldspurger, Hogg, Huberman, Kephart, Stornetta) | 1992 | IEEE Transactions on Software Engineering 18(2) | https://doi.org/10.1109/32.121753 | The founding market-based computational-economy paper: auction/pricing of compute slots. Exactly the "price the workers" ancestor of our mechanism. | Related Work |
| D2 | Economic models for resource management and scheduling in Grid computing | Rajkumar Buyya, David Abramson, Srikumar Venugopal | 2002 | Concurrency and Computation: Practice and Experience 14(13–15) | https://doi.org/10.1002/cpe.690 | Systematic taxonomy of economic/market models (commodity, posted price, bargaining, auction, bid) for scheduling; the standard survey citation for our Related Work. | Related Work |
| D3 | User-Centric Performance Analysis of Market-Based Cluster Batch Schedulers | Brent N. Chun, David E. Culler | 2003 | 2nd IEEE/ACM Int'l Symposium on Cluster Computing and the Grid (CCGrid) | https://doi.org/10.1109/CCGRID.2002.1017109 | Empirically compares market-based batch schedulers for clusters — the closest empirical precedent for pricing *batch jobs* (our tasks) rather than network flows. Authors verified only via secondary citation, DOI/venue/year verified. | Related Work; Methodology |
| D4 | Dominant Resource Fairness: Fair Allocation of Multiple Resource Types | Ali Ghodsi, Matei Zaharia, Benjamin Hindman, Andy Konwinski, Scott Shenker, Ion Stoica | 2011 | NSDI 2011 (no DOI; USENIX landing URL the canonical one, **not re-verified — the nsdi11 URL I tried returned 404**) | Tech report mirror: https://www2.eecs.berkeley.edu/Pubs/TechRpts/2011/EECS-2011-18.pdf | The dominant non-game-theoretic multi-resource allocation baseline for clusters (CPU + memory + …); the fairness baseline our social cost must be compared against. | Related Work; Methodology |
| D5 | Sparrow: Distributed, Low Latency Scheduling | Kay Ousterhout, Patrick Wendell, Matei Zaharia, Ion Stoica | 2013 | SOSP 2013 (24th ACM Symposium on Operating Systems Principles) | https://doi.org/10.1145/2517349.2522716 | Randomized *sampling*-based task placement across many workers — the natural scheduling baseline for "many validation workers, small tasks" and the comparison point for our priced allocation. | Methodology; Related Work |
| D6 | A New Class of Combinatorial Markets with Covering Constraints: Algorithms and Applications | Nikhil Devanur, Jugal Garg, Ruta Mehta, Vijay V. Vazirani, Sadra Yazdanbod | 2015 (v1 title: "A Market for Scheduling, with Applications to Cloud Computing"; v2 2017) | arXiv:1511.08748, cs.GT (peer-reviewed venue **unverified**) | https://doi.org/10.48550/arXiv.1511.08748 | Market for *delay-minimizing* scheduling/cloud allocation with covering constraints and equilibrium existence + polynomial equilibrium computation; the market-design counterpart to our priced equilibrium. | Related Work; Analysis |

*Note on bucket D:* I found **no** paper that models CI/build-farm or test-suite execution as a congestion/potential game with prices. Search hits for "game theory CI build farm" returned only decentralized-CI ADRs and an unrelated Inderscience item. This is a genuine gap and is worth stating explicitly in the paper.

---

## E. Congestion / potential games applied to MODERN LLM-AGENT and multi-agent SE workloads (2024–2026)

| # | Title | Authors | Year | Venue | DOI / URL | Relevance | Supports |
|---|---|---|---|---|---|---|---|
| E1 | A Stackelberg Framework for Resource-Aware LLM Agents: Learning, Repair, and Conditional Guarantees | Baoxun Wang | 2026 | arXiv:2606.23026, cs.AI (venue **unverified**) | https://doi.org/10.48550/arXiv.2606.23026 | See §0.1. Leader–follower incentive design for LLM-agent context/tool budgets. | Related Work; Methodology |
| E2 | The Price of Anarchy in Disaggregated Inference | Athos Georgiou | 2026 | arXiv:2606.17081, cs.AR (cross-listed cs.GT, cs.DC, cs.AI; venue **unverified**) | https://doi.org/10.48550/arXiv.2606.17081 | **The closest modern LLM-workload congestion game.** Models prefill/decode GPU pools as coupled games, incl. a *congestion game with positive externalities* for request routing, and measures PoA on a real 3-node B200 cluster (3.1× PoA reduction via adaptive routing). | Related Work; Problem Formulation |
| E3 | Socially-Weighted Alignment: A Game-Theoretic Framework for Multi-Agent LLM Systems | Furkan Mumcu, Yasin Yilmaz | 2026 | arXiv:2602.14471, cs.MA (cross-listed cs.GT; venue **unverified**) | https://doi.org/10.48550/arXiv.2602.14471 | Multi-agent **LLM** shared-resource congestion game with an explicit negative-externality/externality-internalization parameter λ and a critical threshold λ* for congestion stability. Nearest precedent for "internalize the congestion externality inside an LLM agent's local decision rule". | Problem Formulation; Analysis |
| E4 | Pact: A Choreographic Language for Agentic Ecosystems | Kiran Gopinathan, Jack Feser, Michelangelo Naim, Zenna Tavares, Eli Bingham | 2026 | 2nd Int'l Workshop on Choreographic Programming (CP 2026), co-located with PLDI 2026; arXiv:2605.03143 | https://doi.org/10.48550/arXiv.2605.03143 | Maps agentic protocols to a formal game with choices/preferences and computes decision policies; the closest *"game for multi-agent SE protocols"* paper. | Related Work |
| E5 | Shapley-Coop: Credit Assignment for Emergent Cooperation in Self-Interested LLM Agents | Yun Hua, Haosheng Chen, Shiqin Wang, Wenhao Li, Xiangfeng Wang, Jun Luo | 2025 | Advances in Neural Information Processing Systems 38 (NeurIPS 2025), Main Conference | https://doi.org/10.52202/085713-2965 | Shapley-based credit/pricing mechanism for self-interested LLM agents, evaluated on **a software engineering simulation**; i.e. incentive mechanisms for exactly our workload class. | Related Work; Methodology |
| E6 | Towards Transparent and Incentive-Compatible Collaboration in Decentralized LLM Multi-Agent Systems: A Blockchain-Driven Approach | Minfeng Qi, Tianqing Zhu, Lefeng Zhang, Ningran Li, Wanlei Zhou | 2025 | arXiv:2509.16736, cs.MA/cs.CR; an IEEE version exists (IEEE Xplore doc 11368731, exact venue **unverified**) | https://doi.org/10.48550/arXiv.2509.16736 | Task allocation scored by reputation, capability match and **workload** (a congestion-like term), plus a behaviour-shaping incentive mechanism, with GPT-4 agents and Solidity contracts. | Related Work; Methodology |
| E7 | Overcoming Congestion in Edge MoE: A Bi-Level Game-Theoretic Orchestration Framework | Yanxi Chen | 2026 | 2026 International Conference on Signal Processing, Communication and Control Systems (SPCCS) | https://doi.org/10.1109/SPCCS69331.2026.11588633 | Explicitly frames **congestion** in LLM (MoE) serving as a bi-level game-theoretic orchestration problem — closest "congestion + LLM orchestration" title/venue match. (Single author list as returned by Crossref; co-authors possible but unlisted.) | Related Work |
| E8 | The Reasoning Paradox in LLM Coordination Games: A Quantal-Response Mechanism Design Perspective… | Stefanos Drakos | 2026 | Zenodo preprint (not peer-reviewed); DOI verified | https://doi.org/10.5281/zenodo.20019829 | Logit quantal-response (noisy best response) model of LLM agent protocols and equilibrium selection; relevant to our log-linear-learning / noisy-best-response discussion applied to LLM agents. **Low venue quality — cite cautiously.** | Related Work; Methodology |

---

## F. Gap analysis — closest prior work, and what is genuinely novel

**Ranked closest related work:**

1. **A3/B3 (Caragiannis et al., Taxes for linear atomic congestion games, TALA 2010)** — closest on the *analysis* axis: finite atomic congestion games + taxes ⇒ price of anarchy 1. Missing: no pairwise conflict/exposure term and no repository-replica/validation-worker setting.
2. **E2 (Georgiou, Price of Anarchy in Disaggregated Inference, 2026)** — closest on the *modern LLM-compute workload* axis: an actual congestion game (with externalities) over modern LLM infrastructure, with measured PoA. Missing: no potential function, no pricing mechanism, no replicas/validation workers, no PoS.
3. **A10 (Hanaka, Melissinos, Ono, AAMAS 2026)** — closest on the *pairwise-conflict cost* axis: routing where cost depends on agent *pairs* crossing. Missing: no pricing/taxation, no exact potential + social-cost identity.
4. **E3 (Mumcu & Yilmaz, Socially-Weighted Alignment, 2026)** — closest on *externality internalization inside LLM agents*. Missing: no finite atomic potential game, no pairwise term, no PoS = 1 proof.
5. **E1 (Wang, Stackelberg LLM agents, 2026)** — closest on *pricing/incentives for LLM agents*. Missing: leader–follower not simultaneous potential; no congestion or conflict prices; no PoS.
6. **A2 (Monderer & Shapley 1996)** — the formal machinery we extend.

**No located work combines all of:** (i) finite *exact* potential game over repository replicas × validation workers, (ii) a *two-price* mechanism with a congestion-externality price **and** a pairwise conflict/exposure price, (iii) the exact identity "priced local cost difference = Δ social cost", (iv) hence global social-cost minimizers are pure Nash equilibria and PoS = 1, and (v) empirical validation on repository/validation-worker software-engineering workloads. The novelty claim appears defensible; the main risks are (a) the **"PACT" name collision** with two 2026 works, and (b) the pairwise-conflict part being anticipated by crossing-cost routing games (A10) — cite both explicitly.

**Not found at all (state as gaps):**
- Congestion-game or potential-game models of **CI/build-farm / parallel test-suite execution**.
- Mechanism design for **multi-agent software engineering** agents with a formal congestion/potential formulation.
- Any work using the phrase **"price of stability is 1" for priced *atomic* allocation in computing systems** (the result itself exists for taxes/PoA=1 in B3, but not framed as exact-potential ⇒ PoS=1).

---

## G. Full source URL list

- https://doi.org/10.1007/BF01737559 — Rosenthal 1973
- https://doi.org/10.1006/game.1996.0044 — Monderer & Shapley 1996
- https://doi.org/10.1006/game.1996.0027 — Milchtaich 1996
- https://doi.org/10.1016/j.cosrev.2009.04.003 — Koutsoupias & Papadimitriou (journal version)
- https://doi.org/10.1145/506147.506153 — Roughgarden & Tardos 2002
- https://doi.org/10.1145/1060590.1060600 — Christodoulou & Koutsoupias 2005
- https://doi.org/10.1145/2629666 — Bhawalkar, Gairing, Roughgarden 2014
- https://doi.org/10.1145/1007352.1007445 — Fabrikant, Papadimitriou, Talwar 2004
- https://doi.org/10.1016/j.automatica.2025.112796 — Fardno & Etesami 2026
- https://doi.org/10.65109/KETH5148 — Hanaka, Melissinos, Ono, AAMAS 2026
- https://doi.org/10.1145/780542.780618 — Cole, Dodis, Roughgarden 2003
- https://doi.org/10.1145/1868237.1868251 — Caragiannis et al. 2010
- https://doi.org/10.1109/JSAC.2007.070809 — Acemoglu, Johari, Ozdaglar 2007
- https://doi.org/10.48550/arXiv.1910.02343 — Ferguson, Brown, Marden 2020
- https://doi.org/10.1145/3774904.3792480 — Christodoulou et al., WWW 2026
- https://doi.org/10.1006/game.1993.1023 — Blume 1993
- https://doi.org/10.1016/j.geb.2009.08.004 — Alós-Ferrer & Netzer 2010
- https://doi.org/10.1109/TAC.2008.2010885 — Marden, Arslan, Shamma 2009
- https://doi.org/10.1016/j.geb.2012.02.017 — Pradelski & Young 2012
- https://doi.org/10.1146/annurev-control-060117-105102 — Marden & Shamma 2018
- https://doi.org/10.48550/arXiv.2405.15497 — Maddux, Ouhamma, Kamgarpour
- https://doi.org/10.1109/32.121753 — Waldspurger et al. 1992
- https://doi.org/10.1002/cpe.690 — Buyya et al. 2002
- https://doi.org/10.1109/CCGRID.2002.1017109 — Chun & Culler 2003
- https://www2.eecs.berkeley.edu/Pubs/TechRpts/2011/EECS-2011-18.pdf — Ghodsi et al. 2011 (DRF)
- https://doi.org/10.1145/2517349.2522716 — Ousterhout et al. 2013 (Sparrow)
- https://doi.org/10.48550/arXiv.1511.08748 — Devanur et al. 2015/2017
- https://doi.org/10.48550/arXiv.2606.23026 — Wang, Stackelberg LLM agents 2026
- https://doi.org/10.48550/arXiv.2606.17081 — Georgiou, PoA in Disaggregated Inference 2026
- https://doi.org/10.48550/arXiv.2602.14471 — Mumcu & Yilmaz 2026
- https://doi.org/10.48550/arXiv.2605.03143 — Gopinathan et al., Pact (CP 2026)
- https://doi.org/10.52202/085713-2965 — Shapley-Coop, NeurIPS 2025
- https://doi.org/10.48550/arXiv.2509.16736 — Qi et al. 2025
- https://doi.org/10.1109/SPCCS69331.2026.11588633 — Chen 2026, Edge MoE congestion
- https://doi.org/10.5281/zenodo.20019829 — Drakos 2026 (preprint)
- https://doi.org/10.2514/6.2026-2168 — PACT, AIAA SciTech 2026
