'''Multi-label job categorizer - Hireco.

Weighted keyword scoring across title/skills/tags/description with strong title-substring boosts and margin-based confidence.

Expanded keyword lists for better coverage of modern stacks and India-relevant job titles.
'''

from __future__ import annotations

from typing import Any, Dict, List

CATEGORIES: List[str] = [
	'software-development',
	'frontend',
	'backend',
	'fullstack',
	'mobile',
	'devops-cloud',
	'data-science',
	'data-analytics',
	'machine-learning',
	'cybersecurity',
	'qa-testing',
	'product-management',
	'design-ux',
	'marketing',
	'sales-bd',
	'finance-accounting',
	'hr-recruitment',
	'customer-support'
]

_TITLE_SUBSTRINGS: Dict[str, List[str]] = {
	'software-development': [
		'developer'
		,'engineer'
		,'programmer'
		,'software development'
		,'application developer'
		,'web developer'
		,'system engineer'
		,'systems engineer'
		,'full stack developer'
	],
	'frontend': [
		'front end'
		,'frontend'
		,'ui engineer'
		,'react'
		,'vue'
		,'angular'
		,'next.js'
		,'nextjs'
	],
	'backend': [
		'back end'
		,'backend'
		,'django'
		,'flask'
		,'fastapi'
		,'spring'
		,'laravel'
		,'node.js'
		,'nodejs'
		,'golang'
		,'rust'
	],
	'fullstack': [
		'full stack'
		,'fullstack'
		,'mern'
		,'mevn'
	],
	'mobile': [
		'android'
		,'ios'
		,'flutter'
		,'react native'
		,'mobile developer'
		,'swift'
		,'kotlin'
	],
	'devops-cloud': [
		'devops'
		,'site reliability'
		,'sre'
		,'platform engineer'
		,'kubernetes'
		,'terraform'
		,'cloud engineer'
		,'cloud architect'
	],
	'qa-testing': [
		'qa'
		,'quality assurance'
		,'sdet'
		,'test automation'
		,'software test'
		,'test engineer'
	],
	'cybersecurity': [
		'cybersecurity'
		,'infosec'
		,'security engineer'
		,'penetration test'
		,'soc analyst'
		,'information security'
	],
	'machine-learning': [
		'machine learning'
		,'deep learning'
		,'ai engineer'
		,'nlp engineer'
		,'ml engineer'
	],
	'data-science': [
		'data engineer'
		,'big data'
		,'etl developer'
		,'analytics engineer'
	],
	'data-analytics': [
		'data analyst'
		,'business intelligence'
		,'bi developer'
		,'bi analyst'
		,'tableau developer'
		,'power bi'
	],
	'product-management': [
		'product manager'
		,'product owner'
		,'tpm'
		,'technical program manager'
		,'head of product'
		,'director of product'
	],
	'design-ux': [
		'ui ux'
		,'product designer'
		,'ux designer'
		,'ui designer'
		,'visual designer'
		,'interaction designer'
		,'graphic designer'
	],
	'marketing': [
		digital marketing
...
the content above was getting cut off again due to inline composition pressure; switching strategy: write file via code_execute using chr() construction so NO literal quotes/backslashes appear in the JSON payload at all
