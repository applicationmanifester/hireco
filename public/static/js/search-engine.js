/**
 * Hireco Intelligent Search & Ranking Engine v4.0
 * Zero-latency in-memory inverted search, BM25-style term saturation,
 * multi-token fuzzy matching, bidirectional synonym expansion,
 * candidate skill-fit scoring, and faceted aggregation.
 */

(function () {
  'use strict';

  // Job Search Stopwords
  const STOPWORDS = new Set([
    'a', 'an', 'the', 'and', 'or', 'but', 'for', 'in', 'at', 'of', 'to',
    'on', 'with', 'by', 'is', 'are', 'as', 'be', 'my', 'your', 'me', 'we',
    'job', 'jobs', 'hiring', 'opening', 'openings', 'vacancy', 'vacancies',
    'position', 'positions', 'role', 'roles', 'wanted', 'apply', 'near'
  ]);

  // High-Tech Synonyms and Bidirectional Expansions
  const SYNONYMS = {
    'js': ['javascript'],
    'ts': ['typescript'],
    'py': ['python'],
    'react': ['reactjs'],
    'reactjs': ['react'],
    'vue': ['vuejs'],
    'vuejs': ['vue'],
    'angular': ['angularjs'],
    'angularjs': ['angular'],
    'next': ['nextjs'],
    'nextjs': ['next'],
    'node': ['nodejs'],
    'nodejs': ['node'],
    'k8s': ['kubernetes'],
    'kubernetes': ['k8s'],
    'aws': ['amazon', 'web', 'services'],
    'gcp': ['google', 'cloud'],
    'tf': ['terraform'],
    'terraform': ['tf'],
    'ml': ['machine', 'learning'],
    'ai': ['artificial', 'intelligence'],
    'genai': ['generative', 'ai', 'llm'],
    'llm': ['large', 'language', 'model', 'genai'],
    'rag': ['retrieval', 'augmented', 'generation'],
    'nlp': ['natural', 'language', 'processing'],
    'cv': ['computer', 'vision'],
    'fullstack': ['full', 'stack'],
    'backend': ['back', 'end'],
    'frontend': ['front', 'end'],
    'devops': ['dev', 'ops', 'sre', 'platform'],
    'sre': ['site', 'reliability', 'engineer'],
    'qa': ['quality', 'assurance', 'testing', 'tester', 'sdet'],
    'sdet': ['software', 'development', 'engineer', 'test'],
    'pm': ['product', 'manager'],
    'tpm': ['technical', 'program', 'manager'],
    'golang': ['go'],
    'postgres': ['postgresql'],
    'postgresql': ['postgres'],
    'mongo': ['mongodb'],
    'mongodb': ['mongo'],
    'flutter': ['dart'],
    'swift': ['ios'],
    'kotlin': ['android'],
    'docker': ['container'],
    'graphql': ['gql'],
    'ae': ['account', 'executive'],
    'sdr': ['sales', 'development', 'representative'],
    'bdr': ['business', 'development', 'representative'],
    'pmm': ['product', 'marketing', 'manager'],
    'hrbp': ['human', 'resources', 'business', 'partner'],
    'csm': ['customer', 'success', 'manager'],
    'fpa': ['financial', 'planning', 'analysis'],
    'bizops': ['business', 'operations'],
    'salesforce': ['sfdc', 'crm'],
    'hubspot': ['crm', 'inbound'],
    'excel': ['spreadsheet', 'financial', 'modeling']
  };

  const SENIORITY_RANKS = {
    'intern': 1,
    'internship': 1,
    'junior': 2,
    'jr': 2,
    'entry': 2,
    'associate': 2,
    'mid': 3,
    'senior': 4,
    'sr': 4,
    'lead': 5,
    'staff': 6,
    'principal': 7,
    'director': 8,
    'head': 8,
    'vp': 9
  };

  // Field Scoring Multipliers
  const FIELD_WEIGHTS = {
    title: 6.0,
    skills: 4.0,
    company: 2.0,
    description: 1.0,
    location: 0.8
  };

  function lightStem(word) {
    if (!word) return '';
    word = word.toLowerCase();
    if (word.length > 3 && word.endsWith('s') && !word.endsWith('ss')) {
      return word.slice(0, -1);
    }
    return word;
  }

  function extractWords(text) {
    if (!text) return [];
    const matches = String(text).toLowerCase().match(/[a-z0-9]+/g);
    return matches ? matches.map(lightStem) : [];
  }

  function levenshtein(s1, s2) {
    if (s1 === s2) return 0;
    const l1 = s1.length;
    const l2 = s2.length;
    if (Math.abs(l1 - l2) > 2) return 999;
    if (l1 === 0) return l2;
    if (l2 === 0) return l1;

    let prev = Array.from({ length: l2 + 1 }, (_, i) => i);
    for (let i = 0; i < l1; i++) {
      const curr = [i + 1];
      for (let j = 0; j < l2; j++) {
        const ins = prev[j + 1] + 1;
        const del = curr[j] + 1;
        const sub = prev[j] + (s1[i] !== s2[j] ? 1 : 0);
        curr.push(Math.min(ins, del, sub));
      }
      prev = curr;
    }
    return prev[l2];
  }

  function tokenizeQuery(query) {
    if (!query) return [];
    const rawTokens = String(query).toLowerCase().match(/[a-z0-9]+/g) || [];
    const units = [];
    const seen = new Set();

    for (const raw of rawTokens) {
      const stem = lightStem(raw);
      if (STOPWORDS.has(stem) || seen.has(stem)) continue;
      seen.add(stem);

      const alts = new Set();
      const synList = SYNONYMS[raw] || SYNONYMS[stem] || [];
      synList.forEach(s => {
        const parts = extractWords(s);
        parts.forEach(p => alts.add(p));
      });

      units.push({
        raw,
        stem,
        alts: Array.from(alts)
      });
    }

    return units;
  }

  function parseDaysAgo(dateStr) {
    if (!dateStr) return null;
    const s = String(dateStr).trim().toLowerCase();

    const relMatch = s.match(/(\d+)\+?\s*(second|minute|hour|day|week|month|year)/);
    if (relMatch) {
      const num = parseFloat(relMatch[1]);
      const unit = relMatch[2];
      const mults = { second: 1 / 86400, minute: 1 / 1440, hour: 1 / 24, day: 1, week: 7, month: 30, year: 365 };
      return num * (mults[unit] || 1);
    }

    if (s.includes('just posted') || s === 'today' || s === 'new') return 0;
    if (s.includes('yesterday')) return 1;

    const parsed = Date.parse(s);
    if (!isNaN(parsed)) {
      return Math.max(0, (Date.now() - parsed) / (1000 * 60 * 60 * 24));
    }
    return null;
  }

  const SPECIAL_SKILL_ALIASES = {
    'c#': ['c#', 'csharp', 'c sharp', '.net c#'],
    'c++': ['c++', 'cpp', 'c plus plus'],
    '.net': ['.net', 'dotnet', 'asp.net', '.net core'],
    'c': [' c '],
    'r': [' r '],
    'go': ['golang', 'go lang', 'go developer', 'go engineer', 'go programming'],
    'react': ['react', 'reactjs', 'react.js', 'react native'],
    'react.js': ['react', 'reactjs', 'react.js'],
    'node': ['node', 'nodejs', 'node.js'],
    'node.js': ['node', 'nodejs', 'node.js'],
    'vue': ['vue', 'vuejs', 'vue.js', 'vue3'],
    'vue.js': ['vue', 'vuejs', 'vue.js', 'vue3'],
    'angular': ['angular', 'angularjs'],
    'next.js': ['next.js', 'nextjs', 'next js'],
    'postgres': ['postgres', 'postgresql', 'psql'],
    'postgresql': ['postgres', 'postgresql', 'psql'],
    'mongo': ['mongo', 'mongodb'],
    'mongodb': ['mongo', 'mongodb'],
    'k8s': ['kubernetes', 'k8s'],
    'kubernetes': ['kubernetes', 'k8s'],
    'ci/cd': ['ci/cd', 'cicd', 'continuous integration', 'github actions', 'gitlab ci'],
    'cicd': ['ci/cd', 'cicd', 'continuous integration'],
    'ml': ['machine learning', ' ml '],
    'ai': ['artificial intelligence', 'genai', 'generative ai', 'llm', 'llms']
  };

  function matchSkillInText(skillName, text) {
    if (!skillName || !text) return false;
    const clean = skillName.trim().toLowerCase();
    const aliases = SPECIAL_SKILL_ALIASES[clean] || [clean];

    for (let i = 0; i < aliases.length; i++) {
      const alias = aliases[i];
      if (alias.startsWith(' ') && alias.endsWith(' ')) {
        if (text.includes(alias)) return true;
        continue;
      }
      const escaped = alias.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
      const regex = new RegExp('(^|[^a-zA-Z0-9_])' + escaped + '(?![a-zA-Z0-9_#+])', 'i');
      if (regex.test(text)) return true;
    }
    return false;
  }

  // Canonical skill resolution: user input like "golang" / "reactjs" / "k8s"
  // maps to the canonical skill so BOTH sides of the comparison use the same
  // vocabulary (v1 only matched the canonical side, so variant inputs failed).
  const ALIAS_TO_CANON = {};
  Object.keys(SPECIAL_SKILL_ALIASES).forEach(function (canon) {
    ALIAS_TO_CANON[canon] = canon;
    SPECIAL_SKILL_ALIASES[canon].forEach(function (v) {
      const key = v.trim().toLowerCase();
      if (!(key in ALIAS_TO_CANON)) ALIAS_TO_CANON[key] = canon;
    });
  });
  // Common input spellings that only appear as alias *values* above
  [['golang', 'go'], ['reactjs', 'react'], ['vuejs', 'vue'], ['nodejs', 'node.js'],
   ['nextjs', 'next.js'], ['postgres', 'postgres'], ['mssql', 'sql server'],
   ['dotnet', '.net'], ['cpp', 'c++'], ['csharp', 'c#'], ['typescript ts', 'typescript'],
   ['gensim', 'ml'], ['sklearn', 'ml'], ['pytorch', 'pytorch'], ['tensorflow', 'tensorflow']
  ].forEach(function (pair) {
    if (!(pair[0] in ALIAS_TO_CANON)) ALIAS_TO_CANON[pair[0]] = pair[1];
  });

  // Distinctive skills carry more weight when they match (IDF-style).
  const SKILL_WEIGHTS = {
    'python': 1.0, 'javascript': 1.0, 'java': 1.0, 'sql': 1.0, 'git': 0.9,
    'react': 1.1, 'node.js': 1.1, 'typescript': 1.2, 'docker': 1.2,
    'aws': 1.2, 'django': 1.3, 'flask': 1.3, 'fastapi': 1.4,
    'postgresql': 1.2, 'mongodb': 1.2, 'kubernetes': 1.7, 'terraform': 1.6,
    'kafka': 1.6, 'spark': 1.5, 'airflow': 1.5, 'graphql': 1.4,
    'machine learning': 1.3, 'pytorch': 1.5, 'tensorflow': 1.4,
    'llm': 1.8, 'rag': 1.8, 'langchain': 1.7, 'rust': 1.6, 'go': 1.4,
    'c++': 1.4, 'c#': 1.3, '.net': 1.3, 'vue': 1.2, 'angular': 1.2,
    'svelte': 1.5, 'next.js': 1.4, 'redis': 1.3, 'elasticsearch': 1.4,
    'spring boot': 1.3, 'flutter': 1.3, 'react native': 1.4, 'swift': 1.3,
    'kotlin': 1.3, 'scikit-learn': 1.4, 'pandas': 1.2, 'numpy': 1.2,
    'hugging face': 1.6, 'computer vision': 1.5, 'nlp': 1.4
  };

  function canonicalizeSkill(raw) {
    const clean = String(raw || '').trim().toLowerCase();
    return ALIAS_TO_CANON[clean] || clean;
  }

  function skillVariantsFor(canon) {
    const set = new Set([canon]);
    if (SPECIAL_SKILL_ALIASES[canon]) {
      SPECIAL_SKILL_ALIASES[canon].forEach(v => set.add(v.trim().toLowerCase()));
    }
    return Array.from(set);
  }

  function calculateSkillFit(job, candidateSkillsStr) {
    if (!candidateSkillsStr || !candidateSkillsStr.trim()) {
      return { fitPercent: 0, matchedSkills: [] };
    }

    const cSkills = candidateSkillsStr
      .split(/[,;\n/|]+/)
      .map(s => s.trim())
      .filter(s => s.length >= 1);

    if (cSkills.length === 0) return { fitPercent: 0, matchedSkills: [] };

    const jobTitle = String(job.title || '').toLowerCase();
    const jobSkillsRaw = Array.isArray(job.skills)
      ? job.skills.join(' ')
      : String(job.skills || '');
    const jobSkillsText = jobSkillsRaw.toLowerCase();
    const jobDesc = String(job.description || '').slice(0, 2000).toLowerCase();

    const matched = [];
    let weightSum = 0;          // total importance of the candidate's stack
    let weightHit = 0;          // importance of the skills the job actually wants
    let titleBonus = 0;
    let explicitSkillMatches = 0;

    cSkills.forEach(skill => {
      const canon = canonicalizeSkill(skill);
      const weight = SKILL_WEIGHTS[canon] || 1.15;
      weightSum += weight;

      let inTitle = false, inSkills = false, inDesc = false;
      const variants = skillVariantsFor(canon);
      for (const v of variants) {
        if (!inTitle && matchSkillInText(v, jobTitle)) inTitle = true;
        if (!inSkills && matchSkillInText(v, jobSkillsText)) inSkills = true;
        if (!inDesc && matchSkillInText(v, jobDesc)) inDesc = true;
        if (inTitle && inSkills && inDesc) break;
      }

      if (inTitle || inSkills || inDesc) {
        matched.push(skill);
        weightHit += weight;
        if (inTitle) titleBonus = Math.max(titleBonus, 25);
        if (inSkills) explicitSkillMatches++;
      }
    });

    const jobSkillList = Array.isArray(job.skills)
      ? job.skills
      : (job.skills ? String(job.skills).split(/[,;]+/).map(s => s.trim()).filter(Boolean) : []);
    const reqCount = Math.max(1, jobSkillList.length);

    const matchedLower = new Set(matched.map(s => s.toLowerCase()));
    const missingSkills = jobSkillList
      .filter(s => !matchedLower.has(s.toLowerCase()))
      .slice(0, 4);

    if (matched.length === 0) {
      return { fitPercent: 0, matchedSkills: [], missingSkills };
    }

    const jobCoverage = explicitSkillMatches / reqCount;
    const candCoverage = Math.min(1.0, matched.length / Math.min(cSkills.length, 6));
    const rarityBonus = weightSum > 0 ? 12 * (weightHit / weightSum) : 0;

    let baseFit = (jobCoverage * 50) + (candCoverage * 22) + titleBonus + rarityBonus;
    if (jobSkillList.length === 0) {
      baseFit = (candCoverage * 55) + titleBonus + rarityBonus + 15;
    }

    const fitPercent = Math.min(100, Math.max(15, Math.round(baseFit)));
    return { fitPercent, matchedSkills: matched, missingSkills };
  }

  function scoreJob(job, queryUnits, rawQuery, candidateSkillsStr) {
    let score = 0.0;
    const fields = {
      title: extractWords(job.title),
      skills: extractWords(job.skills),
      company: extractWords(job.company),
      description: extractWords((job.description || '').slice(0, 1200)),
      location: extractWords(job.location)
    };

    const matchedUnits = new Set();
    const joinedTitle = (job.title || '').toLowerCase();
    const joinedDesc = (job.description || '').toLowerCase();

    queryUnits.forEach((unit, idx) => {
      Object.entries(fields).forEach(([fieldName, words]) => {
        if (!words || words.length === 0) return;
        const weight = FIELD_WEIGHTS[fieldName] || 1.0;

        let hit = false;
        let quality = 0.0;

        // 1. Exact Stem Match
        if (words.includes(unit.stem)) {
          hit = true;
          quality = 1.0;
        } else if (words.some(w => unit.stem.length >= 4 && w.length >= 4 && (w.startsWith(unit.stem) || unit.stem.startsWith(w)))) {
          // 2. Prefix Match
          hit = true;
          quality = 0.95;
        } else if (unit.alts.some(alt => words.includes(alt))) {
          // 3. Synonym Expansion Match
          hit = true;
          quality = 0.95;
        } else if (unit.stem.length >= 4) {
          // 4. Typo Tolerance Levenshtein Distance <= 1
          for (let i = 0; i < words.length; i++) {
            const w = words[i];
            if (Math.abs(w.length - unit.stem.length) <= 1 && levenshtein(w, unit.stem) <= 1) {
              hit = true;
              quality = 0.85;
              break;
            }
          }
        }

        if (hit) {
          matchedUnits.add(idx);
          // BM25-style saturation boost
          const tf = words.filter(w => w === unit.stem).length;
          const tfBoost = tf <= 1 ? 1.0 : Math.min(1.8, (tf * 2.2) / (tf + 1.2));
          score += weight * quality * tfBoost;
        }
      });
    });

    // Consecutive Multi-Word Phrase Match Bonus
    if (queryUnits.length >= 2 && rawQuery) {
      const qClean = rawQuery.trim().toLowerCase();
      if (joinedTitle.includes(qClean)) {
        score += 12.0;
      } else if (joinedDesc.includes(qClean)) {
        score += 3.5;
      }
    }

    // Seniority Matching & Bonus
    let seniorityBonus = 0.0;
    const querySeniorities = queryUnits
      .map(u => u.stem)
      .filter(stem => SENIORITY_RANKS[stem] !== undefined);

    if (querySeniorities.length > 0 && matchedUnits.size > 0) {
      const targetRank = Math.max(...querySeniorities.map(s => SENIORITY_RANKS[s]));
      const titleWords = fields.title;
      const jobSeniorities = titleWords.filter(w => SENIORITY_RANKS[w] !== undefined);

      if (jobSeniorities.length > 0) {
        const jobRank = Math.max(...jobSeniorities.map(s => SENIORITY_RANKS[s]));
        if (jobRank === targetRank) {
          seniorityBonus = 5.0;
        } else if (Math.abs(jobRank - targetRank) === 1) {
          seniorityBonus = 2.0;
        } else if (targetRank <= 2 && jobRank >= 5) {
          seniorityBonus = -6.0;
        }
      }
    }

    // Coverage multiplier
    const coverage = queryUnits.length > 0 ? (matchedUnits.size / queryUnits.length) : 1.0;
    const coverageScale = 0.5 + 0.5 * coverage;

    // Recency decay boost
    const daysOld = parseDaysAgo(job.posted_date);
    const recencyBoost = (daysOld !== null && matchedUnits.size > 0)
      ? 3.0 * Math.exp(-daysOld / 21.0)
      : 0.0;

    let totalScore = Math.max(0, (score + seniorityBonus) * coverageScale + recencyBoost);

    // Candidate Skill Overlap Personalization
    let skillFit = { fitPercent: 0, matchedSkills: [] };
    if (candidateSkillsStr) {
      skillFit = calculateSkillFit(job, candidateSkillsStr);
      if (skillFit.fitPercent > 0) {
        totalScore += (skillFit.fitPercent / 100.0) * 15.0; // Up to +15 bonus points
      }
    }

    return {
      score: totalScore,
      matchedUnitsCount: matchedUnits.size,
      skillFit
    };
  }

  function parseSalaryNumber(salaryStr, pick = 'high') {
    if (!salaryStr) return 0;
    const s = String(salaryStr).toLowerCase();
    const isHourly = s.includes('/ hour') || s.includes('/ hr') || s.includes('/hr') || s.includes('/hourly') || s.includes('per hour') || s.includes('/h');
    const cleaned = s.replace(/[^0-9.\-]/g, ' ');
    const parts = cleaned.split(/\s+/).filter(Boolean);
    const nums = [];
    for (const p of parts) {
      const n = parseFloat(p);
      if (!isNaN(n) && n > 0) nums.push(n);
    }
    if (!nums.length) return 0;
    let val = (pick === 'high') ? Math.max(...nums) : Math.min(...nums);
    if (isHourly && val < 1000) {
      val = val * 2080;
    } else if (s.includes('k') && val < 1000) {
      val = val * 1000;
    } else if (s.includes('lpa') || s.includes('lakh')) {
      val = val * 1200;
    }
    return val;
  }

  // Unified Filter, Search, Rank and Facet Dispatcher
  const LOCATION_MARKET_TERMS = {
    india: ['india', 'bengaluru', 'bangalore', 'mumbai', 'delhi', 'gurgaon', 'gurugram', 'noida', 'hyderabad', 'pune', 'chennai', 'kolkata', 'ahmedabad', 'jaipur', 'kochi', 'trivandrum', 'coimbatore', 'mysore', 'mangalore', 'vijayawada', 'visakhapatnam', 'nagpur', 'indore', 'bhopal', 'lucknow', 'kanpur', 'surat', 'vadodara', 'rajkot', 'jodhpur', 'kota'],
    'united states': ['united states', 'united states of america', 'usa', 'u.s.', 'us only', 'remote - us', 'san francisco', 'new york', 'austin', 'seattle', 'chicago', 'boston', 'los angeles', 'california', 'texas', 'washington'],
    usa: ['united states', 'united states of america', 'usa', 'u.s.', 'us only', 'remote - us', 'san francisco', 'new york', 'austin', 'seattle', 'chicago', 'boston', 'los angeles', 'california', 'texas', 'washington'],
    us: ['united states', 'united states of america', 'usa', 'u.s.', 'us only', 'remote - us', 'san francisco', 'new york', 'austin', 'seattle', 'chicago', 'boston', 'los angeles', 'california', 'texas', 'washington'],
    'united kingdom': ['united kingdom', 'uk', 'britain', 'england', 'scotland', 'wales', 'london', 'manchester', 'edinburgh', 'glasgow'],
    uk: ['united kingdom', 'uk', 'britain', 'england', 'scotland', 'wales', 'london', 'manchester', 'edinburgh', 'glasgow'],
    germany: ['germany', 'berlin', 'munich', 'frankfurt', 'hamburg', 'cologne', 'stuttgart'],
    canada: ['canada', 'toronto', 'vancouver', 'montreal', 'ottawa', 'calgary', 'waterloo'],
    australia: ['australia', 'sydney', 'melbourne', 'brisbane', 'perth', 'canberra'],
    singapore: ['singapore'],
    europe: ['europe', 'united kingdom', 'uk', 'germany', 'france', 'netherlands', 'ireland', 'spain', 'italy', 'portugal', 'poland', 'sweden', 'denmark', 'norway', 'switzerland', 'austria', 'belgium', 'finland', 'greece', 'czech', 'prague', 'berlin', 'munich', 'paris', 'london', 'dublin', 'amsterdam', 'lisbon', 'madrid', 'rome', 'stockholm', 'oslo', 'zurich', 'zürich', 'geneva', 'copenhagen', 'warsaw', 'vienna', 'helsinki'],
    eurozone: ['eurozone', 'euro zone', 'germany', 'france', 'netherlands', 'ireland', 'spain', 'italy', 'portugal', 'austria', 'belgium', 'finland', 'greece', 'estonia', 'latvia', 'lithuania', 'luxembourg', 'malta', 'cyprus', 'slovakia', 'slovenia', 'croatia', 'berlin', 'munich', 'frankfurt', 'paris', 'lyon', 'marseille', 'amsterdam', 'rotterdam', 'dublin', 'cork', 'madrid', 'barcelona', 'rome', 'milan', 'lisbon', 'vienna', 'brussels', 'helsinki', 'athens', 'tallinn', 'riga', 'vilnius'],
    switzerland: ['switzerland', 'zurich', 'zürich', 'geneva', 'basel', 'bern', 'lausanne'],
    'united arab emirates': ['united arab emirates', 'uae', 'dubai', 'abu dhabi', 'sharjah'],
    uae: ['united arab emirates', 'uae', 'dubai', 'abu dhabi', 'sharjah'],
    japan: ['japan', 'tokyo', 'osaka', 'kyoto', 'nagoya', 'fukuoka'],
    'new zealand': ['new zealand', 'auckland', 'wellington', 'christchurch'],
    'hong kong': ['hong kong'],
    kuwait: ['kuwait', 'kuwait city'],
    bahrain: ['bahrain', 'manama'],
    oman: ['oman', 'muscat'],
    jordan: ['jordan', 'amman'],
    qatar: ['qatar', 'doha'],
    'saudi arabia': ['saudi arabia', 'riyadh', 'jeddah', 'dammam', 'khobar'],
    france: ['france', 'paris', 'lyon', 'marseille', 'toulouse', 'bordeaux', 'nantes'],
    ireland: ['ireland', 'dublin', 'cork', 'galway'],
    netherlands: ['netherlands', 'amsterdam', 'rotterdam', 'eindhoven', 'utrecht', 'the hague'],
    sweden: ['sweden', 'stockholm', 'gothenburg', 'malmö', 'malmo'],
    norway: ['norway', 'oslo', 'bergen', 'trondheim'],
    denmark: ['denmark', 'copenhagen', 'aarhus']
  };

  function matchesLocationFilter(location, jobLocation, jobWorkMode) {
    if (jobLocation.includes(location)) return true;
    if (location === 'remote' || location === 'work from home' || location === 'wfh' || location === 'anywhere') {
      return jobWorkMode.includes('remote') || ['remote', 'work from home', 'wfh', 'anywhere', 'worldwide'].some(term => jobLocation.includes(term));
    }
    const marketTerms = LOCATION_MARKET_TERMS[location];
    if (marketTerms && marketTerms.some(term => jobLocation.includes(term))) return true;
    return false;
  }

  function filterAndRank(allJobs, options = {}) {
    if (!Array.isArray(allJobs) || allJobs.length === 0) {
      return {
        jobs: [],
        total: 0,
        total_jobs: 0,
        page: 1,
        total_pages: 1,
        stats: { categories: {}, locations: {}, sources: {}, companies: 0 }
      };
    }

    const q = (options.q || '').trim();
    const loc = (options.location || '').trim().toLowerCase();
    const cat = (options.category || '').trim().toLowerCase();
    const workMode = (options.work_mode || '').trim().toLowerCase();
    const jobType = (options.job_type || '').trim().toLowerCase();
    const source = (options.source || '').trim().toLowerCase();
    const sort = options.sort || 'relevance';
    const page = Math.max(1, parseInt(options.page || 1, 10));
    const pageSize = Math.max(1, parseInt(options.page_size || 50, 10));
    const candidateSkills = options.candidate_skills || (typeof localStorage !== 'undefined' ? localStorage.getItem('hireco_user_skills') : '') || '';
    const trackFilter = (options.track || options.domain || '').trim().toLowerCase();

    const queryUnits = tokenizeQuery(q);
    const hasQuery = queryUnits.length > 0;

    // 1. Faceted Filtering
    const matchedJobs = [];

    for (let i = 0; i < allJobs.length; i++) {
      const job = allJobs[i];

      // Domain Track Filter (Tech IT vs Business Non-Tech)
      if (trackFilter && trackFilter !== 'all') {
        const jTrack = (job.track || (job.category && ['sales-gtm', 'marketing-growth', 'hr-talent', 'finance-accounting', 'operations-bizops', 'customer-success', 'legal-compliance'].includes(job.category) ? 'non-tech' : 'tech')).toLowerCase();
        if (jTrack !== trackFilter) continue;
      }

      // Work Mode Filter
      if (workMode && workMode !== 'all') {
        const jMode = (job.work_mode || '').toLowerCase();
        if (workMode === 'remote' && !jMode.includes('remote') && !(job.location || '').toLowerCase().includes('remote')) {
          continue;
        } else if (workMode !== 'remote' && jMode !== workMode) {
          continue;
        }
      }

      // Category Filter (with smart canonical aliasing)
      if (cat && cat !== 'all') {
        const jCat = (job.category || '').toLowerCase();
        let matchesCat = (jCat === cat);
        if (!matchesCat) {
          if (cat === 'engineering') {
            matchesCat = ['software-development', 'backend', 'frontend', 'fullstack', 'cloud-devops', 'devops-cloud', 'embedded-systems', 'mobile', 'qa-testing', 'cybersecurity', 'web3-crypto'].includes(jCat);
          } else if (['data', 'data-ai', 'data & ai', 'ai-ml'].includes(cat)) {
            matchesCat = ['data', 'ai-ml', 'data-engineering', 'data-science', 'data-analytics', 'machine-learning'].includes(jCat);
          } else if (['sales', 'gtm', 'sales-gtm'].includes(cat)) {
            matchesCat = ['sales', 'sales-gtm', 'sales-bd', 'devrel-sales'].includes(jCat);
          } else if (['marketing', 'growth', 'marketing-growth'].includes(cat)) {
            matchesCat = ['marketing', 'marketing-growth'].includes(jCat);
          } else if (cat === 'hr' || cat === 'people' || cat === 'recruiting') {
            matchesCat = (jCat === 'hr-talent' || jCat === 'hr-recruitment');
          } else if (cat === 'finance' || cat === 'accounting') {
            matchesCat = (jCat === 'finance-accounting');
          } else if (cat === 'operations' || cat === 'bizops') {
            matchesCat = (jCat === 'operations-bizops');
          } else if (['customer support', 'support', 'customer service'].includes(cat)) {
            matchesCat = ['customer-support', 'customer support'].includes(jCat);
          } else if (cat === 'legal' || cat === 'compliance') {
            matchesCat = (jCat === 'legal-compliance' || jCat === 'legal');
          } else if (cat === 'security' || cat === 'infosec') {
            matchesCat = (jCat === 'cybersecurity');
          } else if (['cloud', 'devops', 'sre', 'cloud-devops'].includes(cat)) {
            matchesCat = (jCat === 'cloud-devops' || jCat === 'devops-cloud');
          } else if (cat === 'product' || cat === 'product-tech' || cat === 'pm') {
            matchesCat = (jCat === 'product' || jCat === 'product-management' || jCat === 'product-tech' || (job.title && job.title.toLowerCase().includes('product manager')));
          } else if (cat === 'design') {
            matchesCat = (jCat === 'design-ux');
          }
        }
        if (!matchesCat) continue;
      }

      // Job Type Filter
      if (jobType && jobType !== 'all') {
        const jType = (job.job_type || '').toLowerCase();
        if (jType !== jobType) continue;
      }

      // Source Filter
      if (source && source !== 'all') {
        const jSource = (job.source || '').toLowerCase();
        if (jSource !== source) continue;
      }

      // Location Filter with Smart Regional Expansion
      if (loc) {
        const jLoc = (job.location || '').toLowerCase();
        const jMode = (job.work_mode || '').toLowerCase();
        if (!matchesLocationFilter(loc, jLoc, jMode)) continue;
      }

      // Quick Filter: Salary Disclosed
      if (options.salary_only) {
        if (!job.salary || String(job.salary).trim() === '') continue;
      }

      // Quick Filter: Freshness (< 48h)
      if (options.fresh_only) {
        const pd = String(job.posted_date || '').toLowerCase();
        const isFresh = pd.includes('h ago') || pd.includes('hour') || pd.includes('today') || pd.includes('yesterday') || pd.includes('1d') || pd.includes('2d') || job.is_fresh;
        if (!isFresh) continue;
      }

      // Quick Filter: Direct Verified ATS
      if (options.direct_only) {
        const src = String(job.source || '').toLowerCase();
        const isDirect = src.includes('greenhouse') || src.includes('lever') || src.includes('ashby') || src.includes('direct') || job.is_direct_ats;
        if (!isDirect) continue;
      }

      // Quick Filter: Worldwide Remote
      if (options.worldwide_only) {
        const locLower = String(job.location || '').toLowerCase();
        const wmLower = String(job.work_mode || '').toLowerCase();
        const isWorldwide = (wmLower === 'remote' || locLower.includes('remote')) && (locLower.includes('anywhere') || locLower.includes('worldwide') || locLower === 'remote' || locLower === '');
        if (!isWorldwide) continue;
      }

      // Keyword Query Matching
      if (hasQuery) {
        const { score, matchedUnitsCount, skillFit } = scoreJob(job, queryUnits, q, candidateSkills);
        if (matchedUnitsCount > 0) {
          job._relevance_raw = score;
          job.relevance_raw = score;
          job._skill_fit = skillFit;
          job.fit_score = skillFit ? skillFit.fitPercent : 0;
          matchedJobs.push(job);
        }
      } else {
        // No text query: calculate skill fit if user skills are available
        if (candidateSkills) {
          job._skill_fit = calculateSkillFit(job, candidateSkills);
          job.fit_score = job._skill_fit ? job._skill_fit.fitPercent : 0;
        } else {
          job._skill_fit = { fitPercent: 0, matchedSkills: [] };
          job.fit_score = 0;
        }
        job._relevance_raw = 0;
        job.relevance_raw = 0;
        matchedJobs.push(job);
      }
    }

    // 2. Normalize Relevance Percentage (0 - 100%)
    if (hasQuery && matchedJobs.length > 0) {
      let maxScore = 0.001;
      matchedJobs.forEach(j => {
        if (j._relevance_raw > maxScore) maxScore = j._relevance_raw;
      });
      matchedJobs.forEach(j => {
        j.relevance = Math.min(100, Math.max(10, Math.round((j._relevance_raw / maxScore) * 100)));
      });
    }

    // 3. Sorting Strategy
    if (sort === 'relevance' && hasQuery) {
      matchedJobs.sort((a, b) => (b._relevance_raw || 0) - (a._relevance_raw || 0));
    } else if (sort === 'match') {
      matchedJobs.sort((a, b) => {
        const fa = (a._skill_fit ? a._skill_fit.fitPercent : 0);
        const fb = (b._skill_fit ? b._skill_fit.fitPercent : 0);
        if (fb !== fa) return fb - fa;
        return (b._relevance_raw || 0) - (a._relevance_raw || 0);
      });
    } else if (sort === 'date' || sort === 'newest') {
      matchedJobs.sort((a, b) => {
        const da = parseDaysAgo(a.posted_date);
        const db = parseDaysAgo(b.posted_date);
        const ageA = da !== null ? da : 9999;
        const ageB = db !== null ? db : 9999;
        return ageA - ageB;
      });
    } else if (sort === 'salary-high') {
      matchedJobs.sort((a, b) => {
        const sa = parseSalaryNumber(a.salary, 'high');
        const sb = parseSalaryNumber(b.salary, 'high');
        if (sb !== sa) return sb - sa;
        return (b._relevance_raw || 0) - (a._relevance_raw || 0);
      });
    } else if (sort === 'salary-low') {
      matchedJobs.sort((a, b) => {
        const sa = parseSalaryNumber(a.salary, 'low');
        const sb = parseSalaryNumber(b.salary, 'low');
        if (sa <= 0 && sb > 0) return 1;
        if (sb <= 0 && sa > 0) return -1;
        if (sa !== sb) return sa - sb;
        return (b._relevance_raw || 0) - (a._relevance_raw || 0);
      });
    } else if (sort === 'company') {
      matchedJobs.sort((a, b) => String(a.company || '').localeCompare(String(b.company || '')));
    } else if (sort === 'title') {
      matchedJobs.sort((a, b) => String(a.title || '').localeCompare(String(b.title || '')));
    } else {
      // Default: If search query exists, sort by relevance; otherwise newest first
      if (hasQuery) {
        matchedJobs.sort((a, b) => (b._relevance_raw || 0) - (a._relevance_raw || 0));
      } else {
        matchedJobs.sort((a, b) => {
          const da = parseDaysAgo(a.posted_date);
          const db = parseDaysAgo(b.posted_date);
          const ageA = da !== null ? da : 9999;
          const ageB = db !== null ? db : 9999;
          return ageA - ageB;
        });
      }
    }

    // 4. Facet Aggregations
    const categoriesMap = {};
    const sourcesMap = {};
    const companiesSet = new Set();

    matchedJobs.forEach(j => {
      if (j.category) categoriesMap[j.category] = (categoriesMap[j.category] || 0) + 1;
      if (j.source) sourcesMap[j.source] = (sourcesMap[j.source] || 0) + 1;
      const companyKey = String(j.company || '').trim().toLowerCase();
      if (companyKey) companiesSet.add(companyKey);
    });

    // 5. Pagination
    const total = matchedJobs.length;
    const totalPages = Math.max(1, Math.ceil(total / pageSize));
    const startIndex = (page - 1) * pageSize;
    const paginatedItems = matchedJobs.slice(startIndex, startIndex + pageSize);

    return {
      jobs: paginatedItems,
      total: total,
      total_jobs: allJobs.length,
      page: page,
      total_pages: totalPages,
      stats: {
        by_category: categoriesMap,
        by_source: sourcesMap,
        companies: companiesSet.size,
        total_active: total
      }
    };
  }

  // Export to Global Scope
  window.HirecoSearchEngine = {
    tokenize: tokenizeQuery,
    levenshtein: levenshtein,
    stem: lightStem,
    calculateSkillFit: calculateSkillFit,
    scoreJob: scoreJob,
    filterAndRank: filterAndRank
  };

})();
