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
    'graphql': ['gql']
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
    const jobDesc = String(job.description || '').slice(0, 1500).toLowerCase();
    const jobCat = String(job.category || '').toLowerCase();

    const matched = [];
    let titleBonus = 0;
    let explicitSkillMatches = 0;

    cSkills.forEach(skill => {
      const lower = skill.toLowerCase();
      const inTitle = matchSkillInText(lower, jobTitle);
      const inSkills = matchSkillInText(lower, jobSkillsText);
      const inDesc = matchSkillInText(lower, jobDesc);

      if (inTitle || inSkills || inDesc) {
        matched.push(skill);
        if (inTitle) titleBonus = Math.max(titleBonus, 25);
        if (inSkills) explicitSkillMatches++;
      }
    });

    if (matched.length === 0) {
      return { fitPercent: 0, matchedSkills: [] };
    }

    const jobSkillList = Array.isArray(job.skills)
      ? job.skills
      : (job.skills ? String(job.skills).split(/[,;]+/).map(s => s.trim()) : []);
    const reqCount = Math.max(1, jobSkillList.length);

    const jobCoverage = explicitSkillMatches / reqCount;
    const candCoverage = Math.min(1.0, matched.length / Math.min(cSkills.length, 6));

    let baseFit = (jobCoverage * 55) + (candCoverage * 25) + titleBonus;
    if (jobSkillList.length === 0) {
      baseFit = (candCoverage * 60) + titleBonus + 15;
    }

    const fitPercent = Math.min(100, Math.max(15, Math.round(baseFit)));
    return { fitPercent, matchedSkills: matched };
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

  // Unified Filter, Search, Rank and Facet Dispatcher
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

    const queryUnits = tokenizeQuery(q);
    const hasQuery = queryUnits.length > 0;

    // 1. Faceted Filtering
    const matchedJobs = [];

    for (let i = 0; i < allJobs.length; i++) {
      const job = allJobs[i];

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
            matchesCat = ['backend', 'frontend', 'fullstack', 'cloud-devops', 'embedded-systems', 'mobile', 'qa-testing'].includes(jCat);
          } else if (cat === 'data' || cat === 'data-ai' || cat === 'data & ai') {
            matchesCat = ['ai-ml', 'data-engineering'].includes(jCat);
          } else if (cat === 'sales' || cat === 'marketing') {
            matchesCat = (jCat === 'devrel-sales');
          } else if (cat === 'security' || cat === 'infosec') {
            matchesCat = (jCat === 'cybersecurity');
          } else if (cat === 'cloud' || cat === 'devops' || cat === 'sre') {
            matchesCat = (jCat === 'cloud-devops');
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
        let matchesLoc = jLoc.includes(loc);

        if (!matchesLoc) {
          if (loc === 'remote') {
            matchesLoc = jMode === 'remote' || jLoc.includes('anywhere') || jLoc.includes('worldwide');
          } else if (loc === 'india' || loc === 'in') {
            matchesLoc = jLoc.includes('bangalore') || jLoc.includes('bengaluru') || jLoc.includes('hyderabad') || jLoc.includes('mumbai') || jLoc.includes('pune') || jLoc.includes('delhi') || jLoc.includes('noida') || jLoc.includes('gurgaon') || jLoc.includes('gurugram') || jLoc.includes('chennai');
          } else if (loc === 'united states' || loc === 'usa' || loc === 'us') {
            matchesLoc = jLoc.includes('united states') || jLoc.includes('usa') || jLoc.includes(' us') || jLoc.endsWith('us') || jLoc.includes('san francisco') || jLoc.includes('new york') || jLoc.includes('austin') || jLoc.includes('seattle') || jLoc.includes('chicago') || jLoc.includes('california') || jLoc.includes('texas');
          } else if (loc === 'united kingdom' || loc === 'uk') {
            matchesLoc = jLoc.includes('united kingdom') || jLoc.includes('london') || jLoc.includes('manchester') || jLoc.includes('england');
          } else if (loc === 'germany') {
            matchesLoc = jLoc.includes('berlin') || jLoc.includes('munich') || jLoc.includes('frankfurt') || jLoc.includes('hamburg') || jLoc.includes('germany');
          } else if (loc === 'canada') {
            matchesLoc = jLoc.includes('toronto') || jLoc.includes('vancouver') || jLoc.includes('montreal') || jLoc.includes('ottawa') || jLoc.includes('canada');
          } else if (loc === 'europe') {
            matchesLoc = jLoc.includes('europe') || jLoc.includes('germany') || jLoc.includes('uk') || jLoc.includes('united kingdom') || jLoc.includes('france') || jLoc.includes('spain') || jLoc.includes('netherlands') || jLoc.includes('poland') || jLoc.includes('portugal') || jLoc.includes('berlin') || jLoc.includes('london') || jLoc.includes('lisbon');
          }
        }
        if (!matchesLoc) continue;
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
    } else if (sort === 'newest') {
      matchedJobs.sort((a, b) => {
        const da = parseDaysAgo(a.posted_date);
        const db = parseDaysAgo(b.posted_date);
        const ageA = da !== null ? da : 9999;
        const ageB = db !== null ? db : 9999;
        return ageA - ageB;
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
      if (j.company) companiesSet.add(j.company);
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
