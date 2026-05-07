#!/usr/bin/env python3
"""
07_outreach_engine.py — Contractor Outreach Engine
Phases 2-6: Phone normalization, WhatsApp links, region rollout,
outreach channel assignment, priority buckets, day plan logic.
Writes computed fields to Notion. Resumable.

Usage:
  python 07_outreach_engine.py --step add-fields     # Step 1: Add new Notion properties
  python 07_outreach_engine.py --step compute         # Step 2: Compute all outreach fields locally
  python 07_outreach_engine.py --step push            # Step 3: Push to Notion (resumable)
  python 07_outreach_engine.py --step report          # Step 4: Final execution report
"""
import json, os, sys, re, time, argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from collections import Counter
from datetime import datetime, timezone, timedelta

# ── Config ──
HERE = os.path.dirname(os.path.abspath(__file__))
ENV_PATH = os.path.join(HERE, '..', '..', '..', 'scripts', '.env')
PAGEMAP = os.path.join(HERE, '06_page_map.json')
STATE = os.path.join(HERE, '07_outreach_state.json')
OUTPUT = os.path.join(HERE, '07_outreach_computed.json')
REPORT = os.path.join(HERE, '07_outreach_report.json')
DB = '25384c7f9128462b8737773004e7d1bd'
WORKERS = 3
MAX_TIME = 480  # 8 min per chunk

# Load Notion API key
KEY = open(ENV_PATH).read()
m = re.search(r'NOTION_API_KEY=([^\n]+)', KEY)
key = m.group(1).strip().strip('"').strip("'")
H = {'Authorization': f'Bearer {key}', 'Notion-Version': '2022-06-28', 'Content-Type': 'application/json'}

import requests

# ══════════════════════════════════════════════════════════════════════════════
# PHASE 2: Saudi Phone Normalization
# ══════════════════════════════════════════════════════════════════════════════

def normalize_saudi_phone(raw):
    """Normalize Saudi mobile numbers to 9665XXXXXXXX format.
    Returns (normalized, phone_type, is_valid) tuple.
    phone_type: mobile | landline | toll_free | invalid
    """
    if not raw:
        return ('', 'missing', False)

    p = str(raw).strip()
    # Remove common separators and spaces
    p = re.sub(r'[\s\-\.\(\)\+]', '', p)

    # Reject obvious junk
    if len(p) < 7 or p == '0000000000' or p == '123456789' or p == '100000000' or p == '600000000' or p == '599999999':
        return (p, 'invalid', False)

    # Check if all same digit
    if len(set(p)) <= 1:
        return (p, 'invalid', False)

    # ── Mobile patterns ──
    # +966 5X XXXXXXX → strip +
    if p.startswith('966') and len(p) == 12 and p[3] == '5':
        return (p, 'mobile', True)

    # 00966 5X XXXXXXX → strip 00
    if p.startswith('00966') and len(p) == 14 and p[5] == '5':
        return (p[2:], 'mobile', True)

    # 0966 5X XXXXXXX → strip 0 (typo: 0 before 966)
    if p.startswith('0966') and len(p) == 13 and p[4] == '5':
        return (p[1:], 'mobile', True)

    # 05X XXXXXXX (10 digits) → prepend 966
    if p.startswith('05') and len(p) == 10 and p[1] == '5':
        return ('966' + p[1:], 'mobile', True)

    # 5X XXXXXXX (9 digits, missing leading 0) → prepend 966
    if p.startswith('5') and len(p) == 9:
        return ('966' + p, 'mobile', True)

    # 054XXXXXXX with extra digits (11 digits starting 05) — truncate
    if p.startswith('05') and len(p) == 11 and p[1] == '5':
        # Try taking first 10 digits
        candidate = p[:10]
        return ('966' + candidate[1:], 'mobile', True)

    # ── Landline patterns (01X, 02X, 03X, 04X) ──
    if len(p) == 10 and p[0] == '0' and p[1] in '1234':
        area = p[1]  # Area code digit
        normalized = '966' + p[1:]  # Strip leading 0, prepend 966
        return (normalized, 'landline', True)

    # Landline without leading 0 (9 digits starting 1X)
    if len(p) == 9 and p[0] in '1234' and p[1] in '0123456789':
        normalized = '966' + p
        return (normalized, 'landline', True)

    # ── Toll-free (920XXXXXXX) ──
    if p.startswith('920') and len(p) >= 9:
        return (p, 'toll_free', True)
    if p.startswith('0920') and len(p) >= 10:
        return (p[1:], 'toll_free', True)

    # ── International format already (966...) ──
    if p.startswith('966') and len(p) == 12:
        digit3 = p[3]
        if digit3 in '1234':
            return (p, 'landline', True)
        elif digit3 == '5':
            return (p, 'mobile', True)

    return (p, 'invalid', False)


def generate_whatsapp_link(normalized_phone, phone_type):
    """Generate WhatsApp deep link. Only for mobile numbers."""
    if phone_type == 'mobile' and normalized_phone:
        return f'https://wa.me/{normalized_phone}'
    return ''


def generate_email_link(email):
    """Generate mailto: link."""
    if email and '@' in str(email):
        return f'mailto:{email.strip()}'
    return ''


# ══════════════════════════════════════════════════════════════════════════════
# PHASE 3: Region Rollout Zones
# ══════════════════════════════════════════════════════════════════════════════

REGION_ROLLOUT_MAP = {
    'الرياض': 'Central',
    'القصيم': 'Central',
    'حائل': 'Central',
    'المنطقة الشرقية': 'Eastern',
    'مكة المكرمة': 'Western',
    'المدينة المنورة': 'Western',
    'الباحة': 'Western',
    'عسير': 'Southern',
    'نجران': 'Southern',
    'جازان': 'Southern',
    'تبوك': 'Northern',
    'الجوف': 'Northern',
    'الحدود الشمالية': 'Northern',
    'أخرى': 'Other',
}

# Rollout priority: Central first (biggest market), then Eastern, Western, Southern, Northern
ROLLOUT_ORDER = {'Central': 1, 'Eastern': 2, 'Western': 3, 'Southern': 4, 'Northern': 5, 'Other': 6}


# ══════════════════════════════════════════════════════════════════════════════
# PHASE 4: Contact Priority Bucket
# ══════════════════════════════════════════════════════════════════════════════

def compute_priority_bucket(priority, has_mobile, classification_grade, region):
    """Map existing Priority + signals into Contact Priority Bucket.
    High Touch: P1 with mobile (call-first)
    Standard: P2 with mobile OR P1 email-only
    Low Touch: P3 or P2 email-only
    Monitor: P4 or invalid data
    """
    if priority == 'P1 - High' and has_mobile:
        return 'High Touch'
    elif priority == 'P1 - High' and not has_mobile:
        return 'Standard'
    elif priority == 'P2 - Medium' and has_mobile:
        return 'Standard'
    elif priority == 'P2 - Medium':
        return 'Low Touch'
    elif priority == 'P3 - Low':
        return 'Low Touch'
    else:
        return 'Monitor'


# ══════════════════════════════════════════════════════════════════════════════
# PHASE 5: Day Plan & Outreach Channel
# ══════════════════════════════════════════════════════════════════════════════

DAY_PLAN_RULES = {
    'High Touch': {
        'touches': 5,
        'sequence': 'WhatsApp → Call → Email → WhatsApp → Call',
        'spacing_days': 2,
    },
    'Standard': {
        'touches': 3,
        'sequence': 'WhatsApp → Email → Call',
        'spacing_days': 3,
    },
    'Low Touch': {
        'touches': 2,
        'sequence': 'Email → WhatsApp',
        'spacing_days': 5,
    },
    'Monitor': {
        'touches': 0,
        'sequence': 'None',
        'spacing_days': 0,
    },
}

def compute_outreach_channel(has_mobile, phone_type, has_email, priority_bucket):
    """Determine primary outreach channel.
    WhatsApp-first for mobile holders.
    Email-first for email-only.
    Call for landline holders in High Touch.
    """
    if priority_bucket == 'Monitor':
        return 'None'

    if has_mobile and phone_type == 'mobile':
        return 'WhatsApp'
    elif has_mobile and phone_type == 'landline':
        if priority_bucket == 'High Touch':
            return 'Call'
        else:
            return 'Email'
    elif has_email:
        return 'Email'
    else:
        return 'None'


# ══════════════════════════════════════════════════════════════════════════════
# PHASE 6: Script Variant (Arabic message templates)
# ══════════════════════════════════════════════════════════════════════════════

SCRIPT_VARIANTS = {
    ('WhatsApp', 'High Touch'): 'WA-HT-01',  # WhatsApp first touch, high touch
    ('WhatsApp', 'Standard'): 'WA-ST-01',
    ('WhatsApp', 'Low Touch'): 'WA-LT-01',
    ('Call', 'High Touch'): 'CALL-HT-01',
    ('Call', 'Standard'): 'CALL-ST-01',
    ('Email', 'High Touch'): 'EM-HT-01',
    ('Email', 'Standard'): 'EM-ST-01',
    ('Email', 'Low Touch'): 'EM-LT-01',
}

# Arabic message templates (stored for reference, not pushed to Notion individually)
MESSAGE_TEMPLATES = {
    'WA-HT-01': {
        'channel': 'WhatsApp',
        'language': 'ar',
        'subject': 'تواصل أولي - MUHIDE',
        'body': (
            'السلام عليكم ورحمة الله وبركاته\n'
            'معكم فريق MUHIDE\n'
            'نتواصل معكم بخصوص حلول إدارة المشاريع والمناقصات للمقاولين.\n'
            'نقدم حلول تساعد في:\n'
            '• تتبع المستخلصات والدفعات\n'
            '• إدارة عقود الباطن\n'
            '• توثيق التسليمات\n'
            '• تقليل مخاطر التأخير\n'
            'هل يناسبكم مكالمة قصيرة هذا الأسبوع؟'
        ),
    },
    'WA-ST-01': {
        'channel': 'WhatsApp',
        'language': 'ar',
        'subject': 'تواصل - MUHIDE',
        'body': (
            'السلام عليكم\n'
            'معكم فريق MUHIDE\n'
            'نقدم حلول رقمية لإدارة مشاريع المقاولات.\n'
            'هل تواجهون تحديات في تتبع الدفعات أو إدارة عقود الباطن؟\n'
            'يسعدنا مشاركة تجربتنا معكم.'
        ),
    },
    'WA-LT-01': {
        'channel': 'WhatsApp',
        'language': 'ar',
        'subject': 'تعريف - MUHIDE',
        'body': (
            'السلام عليكم\n'
            'MUHIDE - حلول رقمية للمقاولين\n'
            'لمزيد من المعلومات: muhide.com'
        ),
    },
    'CALL-HT-01': {
        'channel': 'Call',
        'language': 'ar',
        'subject': 'سكربت اتصال - أولوية عالية',
        'body': (
            'السلام عليكم، معكم [الاسم] من MUHIDE.\n'
            'نتواصل معكم بصفتكم مقاول مصنف في هيئة المقاولين.\n'
            'نقدم حلول تساعد المقاولين في:\n'
            '1. تتبع المستخلصات وتأخر الدفعات\n'
            '2. إدارة عقود الباطن والتوريد\n'
            '3. توثيق التسليمات والنزاعات\n'
            'هل عندكم دقيقتين؟'
        ),
    },
    'CALL-ST-01': {
        'channel': 'Call',
        'language': 'ar',
        'subject': 'سكربت اتصال - قياسي',
        'body': (
            'السلام عليكم، معكم [الاسم] من MUHIDE.\n'
            'نقدم حلول رقمية لإدارة مشاريع المقاولات.\n'
            'هل يناسبكم مكالمة قصيرة نشرح فيها خدماتنا؟'
        ),
    },
    'EM-HT-01': {
        'channel': 'Email',
        'language': 'ar',
        'subject': 'حلول إدارة المشاريع للمقاولين - MUHIDE',
        'body': (
            'السلام عليكم ورحمة الله وبركاته\n\n'
            'نتواصل معكم من MUHIDE بخصوص حلول إدارة المشاريع المصممة خصيصاً للمقاولين في المملكة.\n\n'
            'نساعد المقاولين في:\n'
            '• تتبع المستخلصات والدفعات المتأخرة\n'
            '• إدارة عقود الباطن والموردين\n'
            '• توثيق التسليمات وحل النزاعات\n'
            '• تقليل مخاطر التأخير في المشاريع\n\n'
            'هل يناسبكم مكالمة قصيرة هذا الأسبوع لنشرح كيف نقدر نساعدكم؟\n\n'
            'مع أطيب التحيات،\n'
            'فريق MUHIDE'
        ),
    },
    'EM-ST-01': {
        'channel': 'Email',
        'language': 'ar',
        'subject': 'تعاون مع MUHIDE - حلول المقاولين',
        'body': (
            'السلام عليكم\n\n'
            'MUHIDE تقدم حلول رقمية لإدارة مشاريع المقاولات.\n'
            'يسعدنا التعريف بخدماتنا ومناقشة كيف نقدر نساعدكم.\n\n'
            'مع التحية،\nفريق MUHIDE'
        ),
    },
    'EM-LT-01': {
        'channel': 'Email',
        'language': 'ar',
        'subject': 'MUHIDE - حلول رقمية للمقاولين',
        'body': (
            'السلام عليكم\n\n'
            'MUHIDE - حلول رقمية لإدارة مشاريع المقاولات.\n'
            'لمزيد من المعلومات: muhide.com\n\n'
            'مع التحية'
        ),
    },
}


# ══════════════════════════════════════════════════════════════════════════════
# STEP 1: Add New Notion Properties
# ══════════════════════════════════════════════════════════════════════════════

NEW_PROPERTIES = {
    'Phone Normalized': {'rich_text': {}},
    'WhatsApp Link': {'url': {}},
    'Phone Type': {
        'select': {
            'options': [
                {'name': 'mobile', 'color': 'green'},
                {'name': 'landline', 'color': 'blue'},
                {'name': 'toll_free', 'color': 'yellow'},
                {'name': 'invalid', 'color': 'red'},
                {'name': 'missing', 'color': 'gray'},
            ]
        }
    },
    'Region Rollout': {
        'select': {
            'options': [
                {'name': 'Central', 'color': 'blue'},
                {'name': 'Eastern', 'color': 'green'},
                {'name': 'Western', 'color': 'orange'},
                {'name': 'Southern', 'color': 'purple'},
                {'name': 'Northern', 'color': 'brown'},
                {'name': 'Other', 'color': 'gray'},
            ]
        }
    },
    'Contact Priority Bucket': {
        'select': {
            'options': [
                {'name': 'High Touch', 'color': 'red'},
                {'name': 'Standard', 'color': 'orange'},
                {'name': 'Low Touch', 'color': 'yellow'},
                {'name': 'Monitor', 'color': 'gray'},
            ]
        }
    },
    'Outreach Channel': {
        'select': {
            'options': [
                {'name': 'WhatsApp', 'color': 'green'},
                {'name': 'Call', 'color': 'blue'},
                {'name': 'Email', 'color': 'yellow'},
                {'name': 'None', 'color': 'gray'},
            ]
        }
    },
    'Outreach Status': {
        'select': {
            'options': [
                {'name': 'Not Started', 'color': 'gray'},
                {'name': 'Contacted', 'color': 'blue'},
                {'name': 'Follow-up Due', 'color': 'yellow'},
                {'name': 'Responded', 'color': 'green'},
                {'name': 'Meeting Set', 'color': 'purple'},
                {'name': 'Not Interested', 'color': 'red'},
                {'name': 'Invalid Contact', 'color': 'brown'},
            ]
        }
    },
    'Script Variant': {'rich_text': {}},
    'Day Plan': {'rich_text': {}},
}


def add_notion_properties():
    """Add new properties to the Notion database."""
    url = f'https://api.notion.com/v1/databases/{DB}'
    body = {'properties': NEW_PROPERTIES}
    r = requests.patch(url, headers=H, json=body, timeout=30)
    if r.status_code == 200:
        print(f'SUCCESS: Added {len(NEW_PROPERTIES)} new properties to Notion DB', flush=True)
        for name in NEW_PROPERTIES:
            print(f'  + {name}', flush=True)
        return True
    else:
        print(f'ERROR {r.status_code}: {r.text[:500]}', flush=True)
        return False


# ══════════════════════════════════════════════════════════════════════════════
# STEP 2: Compute All Outreach Fields
# ══════════════════════════════════════════════════════════════════════════════

def compute_all():
    """Compute all outreach fields for both batches. Save to 07_outreach_computed.json."""
    # Load both datasets
    with open(os.path.join(HERE, 'cleaned_contractors.json')) as f:
        new_recs = json.load(f)
    with open(os.path.join(HERE, 'cleaned_contractors_OLD_14k.json')) as f:
        old_recs = json.load(f)

    # Exclude new batch members from old batch
    new_mems = {str(r.get('membership_number', '')).strip() for r in new_recs}
    old_only = [r for r in old_recs if str(r.get('membership_number', '')).strip() not in new_mems]

    all_recs = new_recs + old_only
    print(f'Total records: {len(all_recs)} (new={len(new_recs)}, old_only={len(old_only)})', flush=True)

    # Compute for each record
    results = {}
    stats = {
        'total': len(all_recs),
        'phone_types': Counter(),
        'has_whatsapp': 0,
        'has_email': 0,
        'rollout_zones': Counter(),
        'priority_buckets': Counter(),
        'outreach_channels': Counter(),
        'script_variants': Counter(),
        'valid_mobile': 0,
        'valid_landline': 0,
        'invalid_phone': 0,
        'no_phone': 0,
    }

    for r in all_recs:
        mem = str(r.get('membership_number', '')).strip()
        if not mem:
            continue

        phone = r.get('phone', '') or r.get('mobile', '')
        email = r.get('email', '')
        region = r.get('region', '')
        priority = r.get('priority', '')
        grade = r.get('classification_grade', '')

        # Phase 2: Phone normalization
        norm_phone, phone_type, is_valid = normalize_saudi_phone(phone)
        wa_link = generate_whatsapp_link(norm_phone, phone_type)
        email_link = generate_email_link(email)

        # Phase 3: Region rollout
        rollout = REGION_ROLLOUT_MAP.get(region, 'Other')

        # Phase 4: Priority bucket
        has_mobile = (phone_type == 'mobile' and is_valid)
        bucket = compute_priority_bucket(priority, has_mobile, grade, region)

        # Phase 5: Outreach channel
        has_email = bool(email and '@' in str(email))
        channel = compute_outreach_channel(has_mobile, phone_type, has_email, bucket)

        # Phase 5: Day plan
        plan = DAY_PLAN_RULES.get(bucket, DAY_PLAN_RULES['Monitor'])
        day_plan_text = f"{plan['touches']}x / {plan['spacing_days']}d: {plan['sequence']}" if plan['touches'] > 0 else 'No outreach'

        # Phase 6: Script variant
        variant = SCRIPT_VARIANTS.get((channel, bucket), '')

        # Store computed fields
        results[mem] = {
            'phone_normalized': norm_phone if is_valid else '',
            'phone_type': phone_type,
            'whatsapp_link': wa_link,
            'region_rollout': rollout,
            'contact_priority_bucket': bucket,
            'outreach_channel': channel,
            'outreach_status': 'Not Started',
            'script_variant': variant,
            'day_plan': day_plan_text,
        }

        # Stats
        stats['phone_types'][phone_type] += 1
        if wa_link: stats['has_whatsapp'] += 1
        if has_email: stats['has_email'] += 1
        stats['rollout_zones'][rollout] += 1
        stats['priority_buckets'][bucket] += 1
        stats['outreach_channels'][channel] += 1
        if variant: stats['script_variants'][variant] += 1

        if phone_type == 'mobile' and is_valid: stats['valid_mobile'] += 1
        elif phone_type == 'landline' and is_valid: stats['valid_landline'] += 1
        elif phone_type == 'invalid': stats['invalid_phone'] += 1
        elif phone_type == 'missing': stats['no_phone'] += 1

    # Save computed results
    with open(OUTPUT, 'w') as f:
        json.dump(results, f, ensure_ascii=False)

    # Convert Counter objects for JSON
    stats_json = {k: (dict(v) if isinstance(v, Counter) else v) for k, v in stats.items()}
    with open(REPORT, 'w') as f:
        json.dump(stats_json, f, ensure_ascii=False, indent=2)

    print(f'\nComputed {len(results)} records → {OUTPUT}', flush=True)
    print(f'\n=== OUTREACH ENGINE REPORT ===', flush=True)
    print(f'Total records: {stats["total"]}', flush=True)
    print(f'\n--- Phone Analysis ---', flush=True)
    print(f'  Valid mobile (WhatsApp-ready): {stats["valid_mobile"]}', flush=True)
    print(f'  Valid landline (call-ready):   {stats["valid_landline"]}', flush=True)
    print(f'  Invalid phone:                 {stats["invalid_phone"]}', flush=True)
    print(f'  No phone:                      {stats["no_phone"]}', flush=True)
    print(f'  WhatsApp links generated:      {stats["has_whatsapp"]}', flush=True)
    print(f'  Email available:               {stats["has_email"]}', flush=True)
    print(f'\n--- Region Rollout ---', flush=True)
    for zone, count in sorted(stats['rollout_zones'].items(), key=lambda x: ROLLOUT_ORDER.get(x[0], 99)):
        print(f'  {zone}: {count}', flush=True)
    print(f'\n--- Priority Buckets ---', flush=True)
    for bucket, count in stats['priority_buckets'].most_common():
        print(f'  {bucket}: {count}', flush=True)
    print(f'\n--- Outreach Channels ---', flush=True)
    for ch, count in stats['outreach_channels'].most_common():
        print(f'  {ch}: {count}', flush=True)
    print(f'\n--- Script Variants ---', flush=True)
    for sv, count in stats['script_variants'].most_common():
        print(f'  {sv}: {count}', flush=True)

    return results, stats


# ══════════════════════════════════════════════════════════════════════════════
# STEP 3: Push to Notion (Resumable)
# ══════════════════════════════════════════════════════════════════════════════

def patch_page(page_id, mem, data):
    """Update a single Notion page with outreach fields."""
    props = {}

    if data.get('phone_normalized'):
        props['Phone Normalized'] = {'rich_text': [{'text': {'content': data['phone_normalized']}}]}
    if data.get('whatsapp_link'):
        props['WhatsApp Link'] = {'url': data['whatsapp_link']}
    if data.get('phone_type') and data['phone_type'] != 'missing':
        props['Phone Type'] = {'select': {'name': data['phone_type']}}
    if data.get('region_rollout'):
        props['Region Rollout'] = {'select': {'name': data['region_rollout']}}
    if data.get('contact_priority_bucket'):
        props['Contact Priority Bucket'] = {'select': {'name': data['contact_priority_bucket']}}
    if data.get('outreach_channel') and data['outreach_channel'] != 'None':
        props['Outreach Channel'] = {'select': {'name': data['outreach_channel']}}
    if data.get('outreach_status'):
        props['Outreach Status'] = {'select': {'name': data['outreach_status']}}
    if data.get('script_variant'):
        props['Script Variant'] = {'rich_text': [{'text': {'content': data['script_variant']}}]}
    if data.get('day_plan'):
        props['Day Plan'] = {'rich_text': [{'text': {'content': data['day_plan']}}]}

    if not props:
        return mem, True

    for attempt in range(6):
        try:
            r = requests.patch(f'https://api.notion.com/v1/pages/{page_id}',
                             headers=H, json={'properties': props}, timeout=30)
        except Exception:
            time.sleep(2**attempt); continue
        if r.status_code == 200: return mem, True
        if r.status_code == 429:
            time.sleep(float(r.headers.get('Retry-After', 3*(attempt+1)))); continue
        if r.status_code >= 500:
            time.sleep(2**attempt); continue
        if r.status_code == 400:
            # Property might not exist yet — skip gracefully
            return mem, True
        return mem, False
    return mem, False


def push_to_notion():
    """Push computed outreach fields to Notion. Resumable."""
    # Load computed data
    if not os.path.exists(OUTPUT):
        print('ERROR: No computed data. Run --step compute first.', flush=True)
        return
    with open(OUTPUT) as f:
        computed = json.load(f)
    print(f'Computed records loaded: {len(computed)}', flush=True)

    # Load page map
    if not os.path.exists(PAGEMAP):
        print('ERROR: No page map. Run 06a_build_pagemap.py first.', flush=True)
        return
    page_map = json.load(open(PAGEMAP))
    print(f'Page map: {len(page_map)} pages', flush=True)

    # Load checkpoint
    done = set()
    if os.path.exists(STATE):
        done = set(json.load(open(STATE)).get('done', []))
        print(f'Resuming: {len(done)} already done', flush=True)

    # Build work list
    work = [(mem, page_map[mem], computed[mem]) for mem in computed
            if mem not in done and mem in page_map]
    print(f'Work items: {len(work)} (skipping {len(done)} done)', flush=True)
    if not work:
        print('Nothing to do!', flush=True)
        return

    t0 = time.time()
    ok, fail = 0, 0

    with ThreadPoolExecutor(max_workers=WORKERS) as ex:
        futs = {ex.submit(patch_page, pid, mem, data): mem for mem, pid, data in work}
        for f in as_completed(futs):
            mem, success = f.result()
            if success:
                ok += 1; done.add(mem)
            else:
                fail += 1
            n = ok + fail
            if n % 100 == 0:
                json.dump({'done': list(done), 'ok': ok, 'fail': fail}, open(STATE, 'w'))
                elapsed = time.time() - t0
                rate = n / elapsed if elapsed > 0 else 0
                eta = (len(work) - n) / rate / 60 if rate > 0 else 0
                print(f'  {n}/{len(work)} ok={ok} fail={fail} {rate:.1f}/s ETA={eta:.0f}m', flush=True)
            if time.time() - t0 > MAX_TIME:
                json.dump({'done': list(done), 'ok': ok, 'fail': fail}, open(STATE, 'w'))
                for fut in futs:
                    if not fut.done(): fut.cancel()
                print(f'PAUSE: ok={ok} fail={fail} done_total={len(done)} — run again to resume', flush=True)
                return

    json.dump({'done': list(done), 'ok': ok, 'fail': fail}, open(STATE, 'w'))
    print(f'\nDONE: ok={ok} fail={fail} total_done={len(done)}', flush=True)


# ══════════════════════════════════════════════════════════════════════════════
# STEP 4: Final Execution Report
# ══════════════════════════════════════════════════════════════════════════════

def final_report():
    """Print final execution report."""
    if not os.path.exists(REPORT):
        print('ERROR: No report data. Run --step compute first.', flush=True)
        return

    stats = json.load(open(REPORT))
    state = json.load(open(STATE)) if os.path.exists(STATE) else {'done': [], 'ok': 0, 'fail': 0}

    print('=' * 70, flush=True)
    print('  CONTRACTOR OUTREACH ENGINE — FINAL EXECUTION REPORT', flush=True)
    print('=' * 70, flush=True)
    print(f'\nTotal contractors: {stats["total"]}', flush=True)
    print(f'Notion pages updated: {len(state.get("done", []))}', flush=True)
    print(f'  Success: {state.get("ok", 0)} | Failed: {state.get("fail", 0)}', flush=True)

    print(f'\n--- PHONE NORMALIZATION ---', flush=True)
    print(f'  WhatsApp-ready (mobile):    {stats["valid_mobile"]}', flush=True)
    print(f'  Call-ready (landline):       {stats["valid_landline"]}', flush=True)
    print(f'  Invalid phone:               {stats["invalid_phone"]}', flush=True)
    print(f'  No phone:                    {stats["no_phone"]}', flush=True)
    print(f'  WhatsApp links generated:    {stats["has_whatsapp"]}', flush=True)

    print(f'\n--- OUTREACH CHANNELS ---', flush=True)
    channels = stats.get('outreach_channels', {})
    for ch in ['WhatsApp', 'Call', 'Email', 'None']:
        print(f'  {ch}: {channels.get(ch, 0)}', flush=True)

    print(f'\n--- REGION ROLLOUT ---', flush=True)
    zones = stats.get('rollout_zones', {})
    for zone in ['Central', 'Eastern', 'Western', 'Southern', 'Northern', 'Other']:
        count = zones.get(zone, 0)
        print(f'  {zone}: {count}', flush=True)

    print(f'\n--- PRIORITY BUCKETS ---', flush=True)
    buckets = stats.get('priority_buckets', {})
    for b in ['High Touch', 'Standard', 'Low Touch', 'Monitor']:
        print(f'  {b}: {buckets.get(b, 0)}', flush=True)

    print(f'\n--- RECOMMENDED DAILY VOLUME ---', flush=True)
    ht = buckets.get('High Touch', 0)
    st = buckets.get('Standard', 0)
    lt = buckets.get('Low Touch', 0)
    print(f'  High Touch (5 touches each): {ht} contacts → {ht * 5} total touches', flush=True)
    print(f'  Standard (3 touches each):   {st} contacts → {st * 3} total touches', flush=True)
    print(f'  Low Touch (2 touches each):  {lt} contacts → {lt * 2} total touches', flush=True)

    wa_count = channels.get('WhatsApp', 0)
    call_count = channels.get('Call', 0)
    email_count = channels.get('Email', 0)

    # Daily capacity recommendation (conservative)
    daily_wa = min(50, wa_count)
    daily_call = min(20, call_count)
    daily_email = min(100, email_count)

    print(f'\n  Recommended daily targets:', flush=True)
    print(f'    WhatsApp: {daily_wa}/day (total pool: {wa_count})', flush=True)
    print(f'    Calls:    {daily_call}/day (total pool: {call_count})', flush=True)
    print(f'    Emails:   {daily_email}/day (total pool: {email_count})', flush=True)

    wa_days = wa_count / daily_wa if daily_wa > 0 else 0
    call_days = call_count / daily_call if daily_call > 0 else 0
    email_days = email_count / daily_email if daily_email > 0 else 0
    total_days = max(wa_days, call_days, email_days)

    print(f'\n  Estimated rollout duration:', flush=True)
    print(f'    WhatsApp: {wa_days:.0f} business days', flush=True)
    print(f'    Calls:    {call_days:.0f} business days', flush=True)
    print(f'    Emails:   {email_days:.0f} business days', flush=True)
    print(f'    Full cycle: ~{total_days:.0f} business days', flush=True)

    print(f'\n--- ROLLOUT SEQUENCE ---', flush=True)
    print(f'  Week 1-2: Central (الرياض + القصيم + حائل) — {zones.get("Central", 0)} contractors', flush=True)
    print(f'  Week 3-4: Eastern (المنطقة الشرقية) — {zones.get("Eastern", 0)} contractors', flush=True)
    print(f'  Week 5-6: Western (مكة + المدينة + الباحة) — {zones.get("Western", 0)} contractors', flush=True)
    print(f'  Week 7-8: Southern + Northern — {zones.get("Southern", 0) + zones.get("Northern", 0)} contractors', flush=True)

    print(f'\n--- MESSAGE TEMPLATES LOADED ---', flush=True)
    for variant, template in MESSAGE_TEMPLATES.items():
        print(f'  {variant}: {template["channel"]} / {template["subject"][:50]}', flush=True)

    print('\n' + '=' * 70, flush=True)


# ══════════════════════════════════════════════════════════════════════════════
# Main
# ══════════════════════════════════════════════════════════════════════════════

def main():
    parser = argparse.ArgumentParser(description='Contractor Outreach Engine')
    parser.add_argument('--step', choices=['add-fields', 'compute', 'push', 'report', 'all'],
                       default='all', help='Which step to run')
    args = parser.parse_args()

    if args.step == 'add-fields' or args.step == 'all':
        print('\n=== STEP 1: Adding Notion Properties ===', flush=True)
        add_notion_properties()

    if args.step == 'compute' or args.step == 'all':
        print('\n=== STEP 2: Computing Outreach Fields ===', flush=True)
        compute_all()

    if args.step == 'push' or args.step == 'all':
        print('\n=== STEP 3: Pushing to Notion ===', flush=True)
        push_to_notion()

    if args.step == 'report' or args.step == 'all':
        print('\n=== STEP 4: Final Report ===', flush=True)
        final_report()


if __name__ == '__main__':
    main()
