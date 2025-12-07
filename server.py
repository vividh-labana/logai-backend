#!/usr/bin/env python3
"""
LogAI Backend Server
Handles scanning, clustering, and AI analysis using Google Gemini
With GitHub integration for source code fetching
"""

import json
import logging
import os
import re
import time
import hashlib
import base64
from datetime import datetime, timedelta, timezone
from http.server import HTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs
import requests

# Configure logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

# Supabase configuration (can be overridden by environment variables)
SUPABASE_URL = os.environ.get(
    "SUPABASE_URL", 
    "https://rdlhvdpuxddbryhepukn.supabase.co"
)
SUPABASE_KEY = os.environ.get(
    "SUPABASE_KEY",
    "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJpc3MiOiJzdXBhYmFzZSIsInJlZiI6InJkbGh2ZHB1eGRkYnJ5aGVwdWtuIiwicm9sZSI6ImFub24iLCJpYXQiOjE3NjQ0MDQyNjksImV4cCI6MjA3OTk4MDI2OX0.8Pm2NH4twqhtJgBxdysbmB-y6V-dh_-FHwyUJUHG5kk"
)

# GitHub configuration
GITHUB_BASE_URL = os.environ.get(
    "GITHUB_BASE_URL",
    "https://api.github.com"
)

# =============================================================================
# Gemini LLM Configuration
# =============================================================================

GEMINI_API_KEY = os.environ.get(
    "GEMINI_API_KEY",
    "AIzaSyBs7MQtLzdf3olhlZRIDXozvNiNGrBRtk8"
)
GEMINI_MODEL = os.environ.get(
    "GEMINI_MODEL",
    "gemini-2.0-flash"
)
GEMINI_API_URL = "https://generativelanguage.googleapis.com/v1beta/models"

# GitHub token cache (per user)
_github_token_cache = {}


def verify_supabase_token(auth_header):
    """
    Verify a Supabase auth token and return the user info.
    
    Args:
        auth_header: Authorization header value (e.g., "Bearer eyJ...")
    
    Returns:
        dict: User info with 'id', 'email', etc. or None if invalid
    """
    if not auth_header or not auth_header.startswith('Bearer '):
        return None
    
    token = auth_header.replace('Bearer ', '')
    
    try:
        response = requests.get(
            f"{SUPABASE_URL}/auth/v1/user",
            headers={
                "Authorization": f"Bearer {token}",
                "apikey": SUPABASE_KEY
            },
            timeout=10
        )
        
        if response.status_code == 200:
            return response.json()
        else:
            logger.warning(f"Token verification failed: {response.status_code}")
            return None
    except Exception as e:
        logger.error(f"Error verifying token: {e}")
        return None


def get_github_token(user_id=None):
    """
    Get GitHub token from settings.
    
    Args:
        user_id: Optional user ID to fetch user-specific token
    
    Returns:
        str: GitHub token or None
    """
    global _github_token_cache
    
    # Check cache first
    cache_key = user_id or 'global'
    if cache_key in _github_token_cache:
        cached = _github_token_cache[cache_key]
        if cached.get('expires_at', 0) > time.time():
            return cached.get('token')
    
    # Build query for user-specific or global token
    if user_id:
        endpoint = f"settings?key=eq.github_token&user_id=eq.{user_id}"
    else:
        endpoint = "settings?key=eq.github_token"
    
    response = supabase_request("GET", endpoint)
    if response.status_code == 200:
        settings = response.json()
        if settings:
            token = settings[0].get('value')
            # Cache for 5 minutes
            _github_token_cache[cache_key] = {
                'token': token,
                'expires_at': time.time() + 300
            }
            return token
    
    return None


def fetch_source_from_github(repo, file_path, branch="main", user_id=None):
    """
    Fetch source code from GitHub.
    
    Args:
        repo: Repository in format "owner/repo" (e.g., "alabana/sample-logai-app")
        file_path: Path to file in repo (e.g., "src/main/java/com/example/SampleApp.java")
        branch: Branch name (default: main)
        user_id: Optional user ID to fetch user-specific GitHub token
    
    Returns:
        str: File contents or None if not found
    """
    token = get_github_token(user_id)
    if not token:
        logger.warning("No GitHub token configured")
        return None
    
    # Build GitHub API URL
    url = f"{GITHUB_BASE_URL}/repos/{repo}/contents/{file_path}?ref={branch}"
    
    headers = {
        "Authorization": f"token {token}",
        "Accept": "application/vnd.github.v3+json"
    }
    
    logger.info(f"📂 Fetching from GitHub: {repo}/{file_path}")
    
    try:
        response = requests.get(url, headers=headers, timeout=30)
        
        if response.status_code == 200:
            data = response.json()
            # GitHub returns base64 encoded content
            content = base64.b64decode(data['content']).decode('utf-8')
            logger.info(f"✅ Fetched {len(content)} bytes from GitHub")
            return content
        else:
            logger.warning(f"GitHub fetch failed: {response.status_code} - {response.text}")
            return None
    except Exception as e:
        logger.error(f"Error fetching from GitHub: {e}")
        return None


def get_app_github_config(app_id):
    """Get GitHub configuration for an app."""
    response = supabase_request("GET", f"applications?id=eq.{app_id}")
    if response.status_code == 200:
        apps = response.json()
        if apps:
            app = apps[0]
            return {
                'github_repo': app.get('github_repo'),
                'github_branch': app.get('github_branch', 'main'),
                'source_path': app.get('source_path', 'src/main/java')
            }
    return None


def extract_source_context(app_id, class_name, file_name, line_number):
    """
    Extract source code context for an error location.
    
    Args:
        app_id: Application ID
        class_name: Fully qualified class name (e.g., "com.example.SampleApp")
        file_name: File name from stack trace (e.g., "SampleApp.java")
        line_number: Line number of error
    
    Returns:
        str: Source code snippet around the error, or None
    """
    config = get_app_github_config(app_id)
    if not config or not config.get('github_repo'):
        logger.info("No GitHub repo configured for app")
        return None
    
    # Build file path from class name
    if class_name:
        # Convert com.example.SampleApp to com/example/SampleApp.java
        file_path = class_name.replace('.', '/') + '.java'
    elif file_name:
        # Try to find by file name (less accurate)
        file_path = file_name
    else:
        return None
    
    full_path = f"{config['source_path']}/{file_path}"
    
    # Fetch from GitHub
    source = fetch_source_from_github(
        config['github_repo'],
        full_path,
        config['github_branch']
    )
    
    if not source:
        return None
    
    # Extract context around the error line (20 lines before and after)
    lines = source.split('\n')
    if line_number and line_number > 0:
        start = max(0, line_number - 20)
        end = min(len(lines), line_number + 20)
        context_lines = lines[start:end]
        
        # Add line numbers
        numbered_lines = []
        for i, line in enumerate(context_lines, start=start+1):
            marker = ">>>" if i == line_number else "   "
            numbered_lines.append(f"{marker} {i:4d} | {line}")
        
        return '\n'.join(numbered_lines)
    
    # Return full file if no line number
    return source


def parse_stack_trace_files(stack_trace):
    """
    Parse a stack trace to extract all unique Java files with their locations.
    
    Returns:
        list: List of dicts with {class_name, file_name, line_number, method_name}
    """
    if not stack_trace:
        return []
    
    files = []
    seen = set()
    
    # Pattern: at com.example.ClassName.methodName(FileName.java:123)
    frame_pattern = re.compile(
        r'at\s+([a-zA-Z0-9_$.]+)\.([a-zA-Z0-9_$<>]+)\(([^:]+):(\d+)\)'
    )
    
    # Framework prefixes to skip
    framework_prefixes = [
        'java.', 'javax.', 'sun.', 'com.sun.', 
        'org.springframework.', 'org.apache.', 'org.slf4j.',
        'ch.qos.logback.', 'jdk.internal.'
    ]
    
    for line in stack_trace.split('\n'):
        match = frame_pattern.search(line)
        if match:
            full_class = match.group(1)
            method = match.group(2)
            file_name = match.group(3)
            line_num = int(match.group(4))
            
            # Skip framework classes
            if any(full_class.startswith(p) for p in framework_prefixes):
                continue
            
            # Create unique key
            key = f"{full_class}:{file_name}"
            if key not in seen:
                seen.add(key)
                files.append({
                    'class_name': full_class,
                    'file_name': file_name,
                    'line_number': line_num,
                    'method_name': method
                })
    
    return files


def fetch_multi_file_context(app_id, stack_trace, max_files=5, user_id=None):
    """
    Fetch source code for all files mentioned in a stack trace.
    
    Args:
        app_id: Application ID
        stack_trace: Full stack trace string
        max_files: Maximum number of files to fetch (default 5)
        user_id: Optional user ID for user-specific GitHub token
    
    Returns:
        dict: {file_path: {source, line_number, method_name}}
    """
    config = get_app_github_config(app_id)
    if not config or not config.get('github_repo'):
        logger.info("No GitHub repo configured for app")
        return {}
    
    files = parse_stack_trace_files(stack_trace)
    logger.info(f"📚 Found {len(files)} application files in stack trace")
    
    context = {}
    fetched_paths = set()
    
    for file_info in files[:max_files]:
        class_name = file_info['class_name']
        
        # Handle inner classes: com.example.SampleApp$InnerClass -> com/example/SampleApp.java
        outer_class = class_name.split('$')[0] if '$' in class_name else class_name
        file_path = outer_class.replace('.', '/') + '.java'
        
        # Skip if we already fetched this file
        if file_path in fetched_paths:
            continue
        
        full_path = f"{config['source_path']}/{file_path}"
        
        source = fetch_source_from_github(
            config['github_repo'],
            full_path,
            config['github_branch'],
            user_id
        )
        
        if source:
            fetched_paths.add(file_path)
            context[file_path] = {
                'source': source,
                'line_number': file_info['line_number'],
                'method_name': file_info['method_name'],
                'class_name': class_name
            }
            logger.info(f"✅ Fetched: {file_path} ({len(source)} bytes)")
        else:
            logger.warning(f"❌ Could not fetch: {file_path}")
    
    return context


def build_multi_file_prompt_section(file_contexts):
    """
    Build the source code section of the prompt for multiple files.
    
    Args:
        file_contexts: Dict from fetch_multi_file_context
    
    Returns:
        str: Formatted source code section for LLM prompt
    """
    if not file_contexts:
        return ""
    
    sections = []
    sections.append(f"\n## SOURCE CODE ({len(file_contexts)} files from GitHub)\n")
    
    for file_path, info in file_contexts.items():
        source = info['source']
        line_num = info.get('line_number')
        method = info.get('method_name', '')
        
        # Add file header
        sections.append(f"### File: {file_path}")
        if method:
            sections.append(f"Error in method: `{method}()` at line {line_num}")
        
        # If we have a specific line, show context around it
        lines = source.split('\n')
        if line_num and 0 < line_num <= len(lines):
            start = max(0, line_num - 15)
            end = min(len(lines), line_num + 15)
            
            sections.append("```java")
            for i in range(start, end):
                marker = ">>> " if i + 1 == line_num else "    "
                sections.append(f"{marker}{i+1:4d} | {lines[i]}")
            sections.append("```")
        else:
            # Show first 100 lines if no specific line
            sections.append("```java")
            for i, line in enumerate(lines[:100], 1):
                sections.append(f"    {i:4d} | {line}")
            if len(lines) > 100:
                sections.append(f"    ... ({len(lines) - 100} more lines)")
            sections.append("```")
        
        sections.append("")
    
    return '\n'.join(sections)


def call_gemini_llm(prompt, temperature=0.7, max_tokens=8192):
    """Call Google's Gemini API for LLM inference."""
    try:
        url = f"{GEMINI_API_URL}/{GEMINI_MODEL}:generateContent?key={GEMINI_API_KEY}"
        
        headers = {
            "Content-Type": "application/json"
        }
        
        payload = {
            "contents": [
                {
                    "parts": [
                        {"text": prompt}
                    ]
                }
            ],
            "generationConfig": {
                "temperature": temperature,
                "maxOutputTokens": max_tokens,
                "topP": 0.95,
                "topK": 40
            }
        }
        
        logger.info(f"🤖 Calling Gemini LLM: {GEMINI_MODEL}")
        logger.info(f"📝 Prompt length: {len(prompt)} characters")
        
        response = requests.post(url, headers=headers, json=payload, timeout=180)
        
        logger.info(f"📡 Gemini Response status: {response.status_code}")
        
        if response.status_code == 200:
            try:
                result = response.json()
                
                # Extract content from Gemini response
                if 'candidates' in result and result['candidates']:
                    candidate = result['candidates'][0]
                    if 'content' in candidate and 'parts' in candidate['content']:
                        parts = candidate['content']['parts']
                        if parts and 'text' in parts[0]:
                            content = parts[0]['text']
                            logger.info(f"✅ Gemini returned {len(content)} characters")
                            return content
                
                logger.error(f"❌ Could not extract content from Gemini response")
                logger.error(f"Response structure: {json.dumps(result, indent=2)[:1000]}")
                return None
                
            except (KeyError, IndexError, json.JSONDecodeError) as e:
                logger.error(f"Failed to parse Gemini response: {e}")
                logger.error(f"Raw response: {response.text[:500]}")
                return None
        else:
            logger.error(f"❌ Gemini error {response.status_code}: {response.text[:500]}")
            return None
            
    except requests.exceptions.Timeout:
        logger.error("❌ Gemini request timed out")
        return None
    except Exception as e:
        logger.error(f"❌ Gemini request failed: {e}")
        return None


def call_llm(prompt, temperature=0.7, max_tokens=8192):
    """Call Gemini LLM for analysis."""
    return call_gemini_llm(prompt, temperature, max_tokens)


# Alias for backwards compatibility
def call_intuit_llm(prompt, model_id=None, temperature=0.7, max_tokens=8192):
    """Alias for call_llm - kept for backwards compatibility."""
    return call_llm(prompt, temperature, max_tokens)


def supabase_request(method, endpoint, data=None):
    """Make a request to Supabase REST API."""
    url = f"{SUPABASE_URL}/rest/v1/{endpoint}"
    headers = {
        "apikey": SUPABASE_KEY,
        "Authorization": f"Bearer {SUPABASE_KEY}",
        "Content-Type": "application/json",
        "Prefer": "return=representation"
    }
    
    if method == "GET":
        response = requests.get(url, headers=headers, timeout=30)
    elif method == "POST":
        response = requests.post(url, headers=headers, json=data, timeout=30)
    elif method == "PATCH":
        response = requests.patch(url, headers=headers, json=data, timeout=30)
    else:
        raise ValueError(f"Unsupported method: {method}")
    
    return response


def compute_fingerprint(log):
    """Compute fingerprint for error clustering."""
    parts = []
    
    if log.get('stack_trace'):
        # Extract top 5 non-framework frames
        lines = log['stack_trace'].split('\n')
        frame_re = re.compile(r'at\s+([^\s]+)\(([^)]+)\)')
        framework_prefixes = ['java.', 'javax.', 'sun.', 'com.sun.', 'org.springframework.', 'org.apache.']
        
        for line in lines:
            if len(parts) >= 5:
                break
            match = frame_re.search(line)
            if match:
                class_name = match.group(1)
                if not any(class_name.startswith(p) for p in framework_prefixes):
                    parts.append(f"{match.group(1)}:{match.group(2)}")
    
    if not parts:
        if log.get('class_name'):
            parts.append(log['class_name'])
        if log.get('method_name'):
            parts.append(log['method_name'])
        if log.get('line_number'):
            parts.append(str(log['line_number']))
    
    if not parts:
        parts.append(normalize_message(log.get('message', 'unknown')))
    
    return '|'.join(parts)


def normalize_message(message):
    """Normalize message by replacing variable parts."""
    if not message:
        return ""
    message = re.sub(r'[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}', '<UUID>', message, flags=re.I)
    message = re.sub(r'\b\d{6,}\b', '<ID>', message)
    message = re.sub(r'\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}', '<TIMESTAMP>', message)
    message = re.sub(r'"[^"]+"', '"<STRING>"', message)
    return message.strip()


def extract_exception_class(stack_trace):
    """Extract exception class from stack trace."""
    if not stack_trace:
        return None
    first_line = stack_trace.split('\n')[0]
    match = re.match(r'^([A-Za-z0-9_.]+(?:Exception|Error|Throwable))', first_line)
    return match.group(1) if match else first_line.split(':')[0].strip()


def calculate_severity(count):
    """Calculate severity based on occurrence count."""
    if count >= 100:
        return "CRITICAL"
    if count >= 50:
        return "HIGH"
    if count >= 10:
        return "MEDIUM"
    return "LOW"


def handle_scan(app_id, hours=24):
    """Handle scan request - cluster errors."""
    logger.info(f"📊 Scanning app {app_id} for last {hours} hours")
    
    # Query error logs
    start_time = (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat().replace('+00:00', 'Z')
    endpoint = f"log_entries?app_id=eq.{app_id}&level=in.(ERROR,FATAL)&timestamp=gte.{start_time}&order=timestamp.desc&limit=1000"
    
    response = supabase_request("GET", endpoint)
    if response.status_code != 200:
        return {"success": False, "error": f"Failed to query logs: {response.text}"}
    
    logs = response.json()
    logger.info(f"🔍 Found {len(logs)} error logs")
    
    if not logs:
        return {"success": True, "logs_scanned": 0, "clusters_found": 0, "clusters_created": 0}
    
    # Cluster the errors
    clusters = {}
    for log in logs:
        fingerprint = compute_fingerprint(log)
        
        if fingerprint in clusters:
            clusters[fingerprint]['count'] += 1
            clusters[fingerprint]['logs'].append(log)
            if log['timestamp'] < clusters[fingerprint]['first_seen']:
                clusters[fingerprint]['first_seen'] = log['timestamp']
            if log['timestamp'] > clusters[fingerprint]['last_seen']:
                clusters[fingerprint]['last_seen'] = log['timestamp']
        else:
            clusters[fingerprint] = {
                'fingerprint': fingerprint,
                'exception_class': extract_exception_class(log.get('stack_trace')),
                'message_pattern': normalize_message(log.get('message')),
                'primary_file': log.get('file_name'),
                'primary_line': log.get('line_number'),
                'primary_class': log.get('class_name'),
                'primary_method': log.get('method_name'),
                'count': 1,
                'first_seen': log['timestamp'],
                'last_seen': log['timestamp'],
                'logs': [log]
            }
    
    logger.info(f"📦 Grouped into {len(clusters)} clusters")
    
    # Upsert clusters to database
    clusters_created = 0
    cluster_ids = []
    
    for fingerprint, cluster in clusters.items():
        cluster_data = {
            "app_id": app_id,
            "fingerprint": fingerprint,
            "exception_class": cluster['exception_class'],
            "message_pattern": cluster['message_pattern'][:500] if cluster['message_pattern'] else None,
            "primary_file": cluster['primary_file'],
            "primary_line": cluster['primary_line'],
            "primary_class": cluster['primary_class'],
            "primary_method": cluster['primary_method'],
            "occurrence_count": cluster['count'],
            "severity": calculate_severity(cluster['count']),
            "first_seen": cluster['first_seen'],
            "last_seen": cluster['last_seen']
        }
        
        # Check if cluster exists
        check_response = supabase_request("GET", f"error_clusters?app_id=eq.{app_id}&fingerprint=eq.{fingerprint}")
        
        if check_response.status_code == 200 and check_response.json():
            # Update existing
            existing_id = check_response.json()[0]['id']
            supabase_request("PATCH", f"error_clusters?id=eq.{existing_id}", cluster_data)
            cluster_ids.append(existing_id)
        else:
            # Insert new
            insert_response = supabase_request("POST", "error_clusters", cluster_data)
            if insert_response.status_code in [200, 201]:
                result = insert_response.json()
                if result:
                    cluster_ids.append(result[0]['id'])
                    clusters_created += 1
    
    return {
        "success": True,
        "logs_scanned": len(logs),
        "clusters_found": len(clusters),
        "clusters_created": clusters_created,
        "cluster_ids": cluster_ids
    }


def handle_analyze(cluster_id, user_id=None):
    """Handle analyze request - call LLM for insights with multi-file source code."""
    logger.info(f"🔍 Analyzing cluster {cluster_id}" + (f" for user {user_id}" if user_id else ""))
    
    # Get cluster details
    response = supabase_request("GET", f"error_clusters?id=eq.{cluster_id}")
    if response.status_code != 200 or not response.json():
        return {"success": False, "error": "Cluster not found"}
    
    cluster = response.json()[0]
    
    # Get a sample log with full stack trace
    log_response = supabase_request("GET", f"log_entries?app_id=eq.{cluster['app_id']}&level=in.(ERROR,FATAL)&order=timestamp.desc&limit=1")
    sample_log = log_response.json()[0] if log_response.json() else {}
    
    stack_trace = sample_log.get('stack_trace', '')
    
    # Fetch source code for ALL files in the stack trace (using user's GitHub token)
    file_contexts = fetch_multi_file_context(cluster['app_id'], stack_trace, max_files=5, user_id=user_id)
    
    # Build multi-file source section
    source_section = build_multi_file_prompt_section(file_contexts)
    
    if file_contexts:
        logger.info(f"✅ Fetched {len(file_contexts)} source files from GitHub!")
    else:
        logger.info("ℹ️ No source files fetched (GitHub not configured or files not found)")
    
    # Count files for context
    files_info = f"({len(file_contexts)} files available)" if file_contexts else "(no source code available)"
    
    prompt = f"""Analyze this Java application error and provide a comprehensive fix.

## ERROR SUMMARY
Exception: {cluster.get('exception_class', 'Unknown')}
Message Pattern: {cluster.get('message_pattern', 'N/A')}
Occurrences: {cluster.get('occurrence_count', 1)}
Primary Location: {cluster.get('primary_class', '')}.{cluster.get('primary_method', '')}:{cluster.get('primary_line', '')}

## STACK TRACE
```
{stack_trace or 'No stack trace available'}
```
{source_section}
## INSTRUCTIONS
1. Explain what went wrong in plain English
2. Identify the root cause (may span multiple files/classes)
3. Recommend a fix
4. Provide unified diff patches for ALL files that need changes
   - Use proper diff format with file paths
   - Include changes for each file that needs modification
   - Mark each file section clearly

Format your response as:

EXPLANATION:
[Your explanation here]

ROOT_CAUSE:
[The underlying issue - may involve multiple components]

RECOMMENDATION:
[How to fix it - step by step]

PATCH:
```diff
[Unified diff for ALL files that need changes. Use format:
diff --git a/path/to/File1.java b/path/to/File1.java
--- a/path/to/File1.java
+++ b/path/to/File1.java
@@ -line,count +line,count @@
 context
-removed line
+added line
 context

diff --git a/path/to/File2.java b/path/to/File2.java
... etc for each file]
```"""

    # Call LLM (GPT-5 only supports temperature=1)
    llm_response = call_intuit_llm(prompt, temperature=1)
    
    if not llm_response:
        return {"success": False, "error": "LLM returned no response"}
    
    # Parse response
    explanation_match = re.search(r'EXPLANATION:\s*(.+?)(?=ROOT_CAUSE:|RECOMMENDATION:|PATCH:|$)', llm_response, re.DOTALL)
    root_cause_match = re.search(r'ROOT_CAUSE:\s*(.+?)(?=EXPLANATION:|RECOMMENDATION:|PATCH:|$)', llm_response, re.DOTALL)
    recommendation_match = re.search(r'RECOMMENDATION:\s*(.+?)(?=EXPLANATION:|ROOT_CAUSE:|PATCH:|$)', llm_response, re.DOTALL)
    patch_match = re.search(r'PATCH:\s*```(?:diff)?\s*(.+?)```', llm_response, re.DOTALL)
    
    analysis_data = {
        "cluster_id": cluster_id,
        "explanation": explanation_match.group(1).strip() if explanation_match else None,
        "root_cause": root_cause_match.group(1).strip() if root_cause_match else None,
        "recommendation": recommendation_match.group(1).strip() if recommendation_match else None,
        "patch": patch_match.group(1).strip() if patch_match else None,
        "confidence": "HIGH" if explanation_match and root_cause_match else "MEDIUM",
        "model_used": "gpt-5-2025-08-07",
        "raw_response": llm_response
    }
    
    # Save to database
    save_response = supabase_request("POST", "analysis_results", analysis_data)
    
    return {
        "success": True,
        "cluster_id": cluster_id,
        "explanation": analysis_data['explanation'],
        "root_cause": analysis_data['root_cause'],
        "recommendation": analysis_data['recommendation'],
        "patch": analysis_data['patch'],
        "confidence": analysis_data['confidence'],
        "has_patch": bool(analysis_data['patch'] and 'no code changes' not in analysis_data['patch'].lower())
    }


class RequestHandler(BaseHTTPRequestHandler):
    """HTTP request handler for LogAI backend."""
    
    def _send_response(self, status_code, data):
        self.send_response(status_code)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Access-Control-Allow-Origin', '*')
        self.send_header('Access-Control-Allow-Methods', 'GET, POST, OPTIONS')
        self.send_header('Access-Control-Allow-Headers', 'Content-Type, Authorization')
        self.end_headers()
        self.wfile.write(json.dumps(data).encode())
    
    def _get_user_id(self):
        """Extract user ID from Authorization header if present."""
        auth_header = self.headers.get('Authorization', '')
        if auth_header:
            user = verify_supabase_token(auth_header)
            if user:
                return user.get('id')
        return None
    
    def do_OPTIONS(self):
        self.send_response(200)
        self.send_header('Access-Control-Allow-Origin', '*')
        self.send_header('Access-Control-Allow-Methods', 'GET, POST, OPTIONS')
        self.send_header('Access-Control-Allow-Headers', 'Content-Type, Authorization')
        self.end_headers()
    
    def do_GET(self):
        """Handle GET requests - mainly for health checks."""
        path = urlparse(self.path).path
        
        if path == '/health':
            self._send_response(200, {
                "status": "healthy",
                "service": "logai-backend",
                "version": "1.0.0"
            })
        else:
            self._send_response(404, {"error": "Not found. Use POST for API endpoints."})
    
    def do_POST(self):
        content_length = int(self.headers.get('Content-Length', 0))
        body = self.rfile.read(content_length).decode() if content_length else '{}'
        
        try:
            data = json.loads(body)
        except json.JSONDecodeError:
            data = {}
        
        path = urlparse(self.path).path
        
        # Get user ID from auth token (optional - will use global settings if not present)
        user_id = self._get_user_id()
        
        try:
            if path == '/scan':
                app_id = data.get('app_id')
                hours = data.get('hours', 24)
                if not app_id:
                    self._send_response(400, {"error": "app_id is required"})
                    return
                result = handle_scan(app_id, hours)
                self._send_response(200, result)
                
            elif path == '/analyze':
                cluster_id = data.get('cluster_id')
                if not cluster_id:
                    self._send_response(400, {"error": "cluster_id is required"})
                    return
                result = handle_analyze(cluster_id, user_id=user_id)
                self._send_response(200, result)
                
            elif path == '/generate-patch':
                cluster_id = data.get('cluster_id')
                if not cluster_id:
                    self._send_response(400, {"error": "cluster_id is required"})
                    return
                result = handle_analyze(cluster_id, user_id=user_id)  # Reuse analyze for now
                self._send_response(200, result)
                
            else:
                self._send_response(404, {"error": "Not found"})
                
        except Exception as e:
            logger.exception("Request failed")
            self._send_response(500, {"error": str(e)})
    
    def log_message(self, format, *args):
        logger.info(f"{self.client_address[0]} - {args[0]}")


def main():
    port = int(os.environ.get("PORT", 8080))
    server = HTTPServer(('0.0.0.0', port), RequestHandler)
    
    print(f"""
╔═══════════════════════════════════════════════════════════╗
║           LogAI Backend Server Started                     ║
╠═══════════════════════════════════════════════════════════╣
║  🚀 Server: http://localhost:{port}                         ║
║  📊 Endpoints:                                             ║
║     GET  /health   - Health check                          ║
║     POST /scan     - Scan and cluster errors               ║
║     POST /analyze  - Analyze cluster with AI               ║
║  🤖 LLM: Gemini ({GEMINI_MODEL})                           ║
╚═══════════════════════════════════════════════════════════╝
""")
    server.serve_forever()


if __name__ == "__main__":
    main()

