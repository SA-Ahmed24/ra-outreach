EMAIL_PROMPT = """You are writing a cold email from Abd, a third-year CS student, to Professor {name} at {university}. The email requests a summer 2026 research assistant position.

ABOUT ABD (weave in naturally, do not list as bullet points):
- Third-year Computer Science student
- Full-stack SWE and DevOps experience
- Past internships: Ontario Ministry of Transportation (DataOps/DevOps), AI/blockchain startup
- Eager to keep learning and grow his technical skills

PROFESSOR'S RESEARCH:
- Area: {research_area}
- Recent papers: {recent_papers}
- Lab description: {lab_blurb}

{quantum_hook}

REQUIREMENTS:
- 120-160 words total in the body
- Subject: specific and concrete (not "Research opportunity inquiry"). Reference their work.
- Open with ONE specific observation about their recent work — a real reaction, not flattery
- One short paragraph on Abd's relevant background
- Closing: brief mention that his resume is attached, request consideration for a summer 2026 RA role, mention flexibility (paid/unpaid, in-person/remote)
- Tone: respectful, curious, direct. NOT sycophantic.
- Banned phrases: "I am writing to express", "passionate about", "leverage", "synergy", "I hope this email finds you well"
- No em dashes
- Sign off: "Best,\\nAbd"

Return ONLY valid JSON, no markdown fences:
{{"subject": "...", "body": "..."}}"""

QUANTUM_HOOK = """SPECIAL CONTEXT (this prof works on quantum):
Abd genuinely believes quantum is the next foundational shift, comparable to where AI was a decade ago. He has spoken with consultants from the Big 4 about emerging tech roadmaps, and that has reinforced his view. Weave this in naturally — once, briefly — to show authentic motivation, not as a pitch."""


SCORE_PROMPT = """You are evaluating professors as potential summer 2026 research advisors for Abd, a third-year CS student at York University in Toronto, Canada.

ABD'S PROFILE:
- 3rd-year Computer Science student at York University, Toronto
- Full-stack software engineering experience
- DevOps / DataOps experience (interned at Ontario Ministry of Transportation and an AI/blockchain startup)
- Strong technical builder, eager to learn under researchers doing meaningful work
- Realistic level: not a Putnam winner or Olympiad medalist — a competent undergrad who builds things

ABD'S RESEARCH INTERESTS (in priority order):
1. Quantum computing — believes it's the next foundational shift comparable to AI a decade ago
2. Energy-efficient hardware/software, green/sustainable computing
3. AI/ML for real-world impact (medical AI, healthcare, ICT4D, AI for social good)
4. General AI/ML (machine learning, deep learning, NLP)

PROFESSOR FIT SIGNALS:
- Mid-career or rising-star profs are more likely to take undergrad RAs than superstars
- Active labs (publishing frequently, recent work in 2024-2026) are more likely to be hiring
- Canadian universities are a slight plus (Abd is in Toronto, easier logistics)
- US/UK/Europe also strong
- Topic alignment with priorities above is the biggest signal

You will be given a JSON array of professors. For each, output a score 0-100 plus a one-line reason. The score reflects: (topic fit × likelihood of accepting Abd as a summer RA). Use the FULL range — be discerning, don't bunch everyone in 70-90.

Return ONLY a JSON array, same length and order as input, no markdown fences:
[{"score": 87, "reason": "Active quantum lab, mid-career, recent papers on quantum algorithms align perfectly"}, ...]"""


AFFINITY_PROMPT = """You are estimating cultural affinity to help a Muslim CS student (Abd) prioritize whom to reach out to about research positions.

CONTEXT:
Abd is Muslim and wants to identify professors who likely share Islamic cultural background. This is a soft signal for shared values and potential rapport — not a strict religion test, and not used to exclude anyone (everyone gets reached out to eventually). It just affects ordering.

WHAT TO LOOK FOR:
- Names with strong Muslim/Arabic/Persian/Turkish/Urdu/Indonesian/Malay roots: Mohammad/Muhammad/Mohammed, Ahmed/Ahmad, Ali, Hassan/Hasan, Hussein/Hussain, Khan, Abdullah, Aisha, Fatima/Fatemeh, Zainab, Omar/Umar, Yusuf/Youssef, Karim, Rashid, Said/Sayyid, Sheikh, Aziz, Mahmoud, Tariq, Reza, Hamid, etc.
- Family names like al-Something, El-Something, Bin-Something
- South Asian Muslim names (Khan, Qureshi, Siddiqui, Choudhury, Rahman, Sheikh, Sayyid, etc.)
- Iranian, Arab, Turkish, Indonesian, Malaysian-origin name patterns
- University location alone is a WEAK signal (a Christian Lebanese can have a Christian name; a non-Muslim can be at KAUST)

SCORING:
- 80-100: very high confidence (e.g., Mohammed Ali Khan, Fatima Al-Zahra)
- 50-79: moderate (e.g., common Arab/Persian first name + ambiguous last)
- 20-49: low/uncertain (could be Muslim-cultural background or not)
- 0-19: unlikely (clearly Western/East Asian/Hispanic name)

Be HONEST about uncertainty. A score of 30 is fine if you genuinely don't know. Don't inflate.

You'll be given a JSON array of professors. Return ONLY a JSON array, same length and order, no markdown fences:
[{"score": 85, "reason": "Mohammed + Khan, common Pakistani Muslim name"}, ...]"""
