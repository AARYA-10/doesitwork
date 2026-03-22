from flask import Flask, render_template, request, jsonify, send_file
import os
import zipfile
import subprocess
import time
import json
import threading
from datetime import datetime
import requests
import re

# Load .env file for API keys
try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass  # dotenv not installed — will use system env vars

# Groq LLM client
try:
    from groq import Groq
    GROQ_CLIENT = Groq(api_key=os.environ.get("GROQ_API_KEY"))
    GROQ_AVAILABLE = True
    print("✅ Groq LLM client initialized")
except Exception as e:
    GROQ_CLIENT = None
    GROQ_AVAILABLE = False
    print(f"⚠️ Groq not available — falling back to regex discovery: {e}")

app = Flask(__name__)

# Configuration
UPLOAD_FOLDER = 'uploads'
TEMP_FOLDER = 'temp_projects'
REPORTS_FOLDER = 'reports'

os.makedirs(UPLOAD_FOLDER, exist_ok=True)
os.makedirs(TEMP_FOLDER, exist_ok=True)
os.makedirs(REPORTS_FOLDER, exist_ok=True)


@app.route('/')
def index():
    return render_template('index.html')


@app.route('/report/<report_filename>')
def view_report(report_filename):
    report_path = os.path.join(REPORTS_FOLDER, report_filename)
    if os.path.exists(report_path):
        return send_file(report_path)
    return "Report not found", 404


@app.route('/evaluate', methods=['POST'])
def evaluate():
    try:
        if 'zipfile' not in request.files:
            return jsonify({'error': 'No file uploaded'}), 400

        file = request.files['zipfile']
        team_id = request.form.get('team_id', 'DEMO_TEAM')

        if file.filename == '':
            return jsonify({'error': 'No file selected'}), 400

        timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        filename = f"{team_id}_{timestamp}.zip"
        filepath = os.path.join(UPLOAD_FOLDER, filename)
        file.save(filepath)

        result = evaluate_project(filepath, team_id, timestamp)

        return jsonify(result)

    except Exception as e:
        return jsonify({'error': str(e)}), 500


def evaluate_project(zip_path, team_id, timestamp):
    """Main evaluation function with detailed reporting"""

    start_time = time.time()

    results = {
        'team_id': team_id,
        'timestamp': timestamp,
        'evaluation_id': f"EVAL_{timestamp}",
        'steps': [],
        'final_score': 0,
        'status': 'in_progress',
        'errors': [],
        'warnings': []
    }

    # STEP 1: Extract zip file
    results['steps'].append({
        'name': 'Extracting zip file',
        'status': 'in_progress'
    })

    project_path = os.path.join(TEMP_FOLDER, f"{team_id}_{timestamp}")

    try:
        with zipfile.ZipFile(zip_path, 'r') as zip_ref:
            zip_ref.extractall(project_path)

        results['steps'][-1]['status'] = 'completed'
        results['steps'][-1]['message'] = 'Extracted successfully'
    except Exception as e:
        results['steps'][-1]['status'] = 'failed'
        results['steps'][-1]['message'] = str(e)
        results['status'] = 'failed'
        results['errors'].append(f'Extraction failed: {str(e)}')
        generate_detailed_report(results, team_id, timestamp, time.time() - start_time)
        return results

    # STEP 2: Check for docker-compose.yaml
    results['steps'].append({
        'name': 'Checking for docker-compose.yaml',
        'status': 'in_progress'
    })

    docker_file = find_docker_file(project_path)

    if not docker_file:
        results['steps'][-1]['status'] = 'failed'
        results['steps'][-1]['message'] = 'No docker-compose.yaml found - REQUIRED for evaluation'
        results['final_score'] = 0
        results['status'] = 'completed'
        results['errors'].append('Missing docker-compose.yaml file')
        generate_detailed_report(results, team_id, timestamp, time.time() - start_time)
        return results

    results['steps'][-1]['status'] = 'completed'
    results['steps'][-1]['message'] = 'docker-compose.yaml found (mandatory requirement met)'

    # STEP 3: Check for .feature files (optional — enables precise testing mode)
    results['steps'].append({
        'name': 'Checking for .feature test files',
        'status': 'in_progress'
    })

    feature_files = find_feature_files(project_path)

    if not feature_files:
        results['steps'][-1]['status'] = 'completed'
        results['steps'][-1]['message'] = 'No .feature files found — auto endpoint discovery will be used'
        results['warnings'].append('No .feature files found - endpoints will be auto-discovered')
    else:
        results['steps'][-1]['status'] = 'completed'
        results['steps'][-1]['message'] = f'Found {len(feature_files)} .feature file(s) — precise testing mode enabled'
        results['feature_files_found'] = [os.path.basename(f) for f in feature_files]

    # Run source code analysis SYNCHRONOUSLY right after extraction
    # so we know the files are definitely there
    source_scan_result = []
    llm_analysis_result = []

    llm_result = llm_analyze_project(project_path)
    if llm_result:
        llm_analysis_result.append(llm_result)
        for ep in llm_result.get('endpoints', []):
            path = ep.get('path')
            if path and path not in source_scan_result:
                source_scan_result.append(path)
        print(f"🤖 LLM analysis complete — {len(source_scan_result)} endpoints found")
    else:
        print("🔍 Falling back to regex source scan...")
        found = discover_endpoints_from_source(project_path)
        source_scan_result.extend(found)

    # STEP 4: Start Docker
    results['steps'].append({
        'name': 'Starting Docker containers',
        'status': 'in_progress'
    })

    docker_success, docker_msg = start_docker(project_path)

    if not docker_success:
        results['steps'][-1]['status'] = 'failed'
        results['steps'][-1]['message'] = docker_msg
        results['errors'].append(f'Docker startup failed: {docker_msg}')
        cleanup_docker(project_path)
        results['status'] = 'completed'
        generate_detailed_report(results, team_id, timestamp, time.time() - start_time)
        return results

    results['steps'][-1]['status'] = 'completed'
    results['steps'][-1]['message'] = 'Docker containers started successfully'

    # STEP 5: Smart wait — poll until container responds (max 600s)
    results['steps'].append({
        'name': 'Waiting for containers to be ready',
        'status': 'in_progress'
    })

    endpoint = extract_endpoint_from_docker_compose(docker_file)
    container_ready = False
    waited = 0
    MAX_WAIT = 600  # 10 minutes — accounts for Docker build time on first run

    if endpoint:
        print(f"⏳ Polling {endpoint} until ready (max {MAX_WAIT}s)...")
        while waited < MAX_WAIT:
            try:
                resp = requests.get(endpoint, timeout=3)
                container_ready = True
                print(f"✅ Container responded after {waited}s")
                break
            except Exception:
                if waited % 30 == 0 and waited > 0:
                    print(f"⏳ Still waiting... {waited}s elapsed (max {MAX_WAIT}s)")
                time.sleep(5)
                waited += 5

    # Wait for container to be ready
    scan_thread_done = True  # no thread anymore

    if container_ready:
        results['steps'][-1]['status'] = 'completed'
        results['steps'][-1]['message'] = f'Container ready after ~{waited}s'
    else:
        results['steps'][-1]['status'] = 'completed'
        results['steps'][-1]['message'] = f'Container did not respond within {MAX_WAIT}s — proceeding with partial results'
        results['warnings'].append(f'Container took longer than {MAX_WAIT}s to start — results may be incomplete')

    # STEP 6: Discover endpoints
    results['steps'].append({
        'name': 'Discovering API endpoints',
        'status': 'in_progress'
    })

    all_endpoints = []
    discovery_method = []
    llm_data = llm_analysis_result[0] if llm_analysis_result else None

    # Priority 1: LLM analysis
    if llm_data and llm_data.get('endpoints'):
        llm_paths = [ep['path'] for ep in llm_data['endpoints'] if ep.get('path')]
        all_endpoints.extend(llm_paths)
        discovery_method.append(f'LLM analysis ({len(llm_paths)} endpoints)')
        print(f"🤖 Using LLM-discovered endpoints: {llm_paths[:5]}")

    # Priority 2: Swagger/OpenAPI (if Docker is up)
    if endpoint:
        swagger_endpoints = discover_endpoints_from_swagger(endpoint)
        if swagger_endpoints:
            new_swagger = [e for e in swagger_endpoints if e not in all_endpoints]
            all_endpoints.extend(new_swagger)
            discovery_method.append(f'Swagger/OpenAPI ({len(new_swagger)} additional)')

    # Priority 3: Regex fallback (only if LLM didn't run)
    if not llm_data and source_scan_result:
        new_from_regex = [e for e in source_scan_result if e not in all_endpoints]
        all_endpoints.extend(new_from_regex)
        discovery_method.append(f'Regex source scan ({len(new_from_regex)} endpoints)')

    # Deduplicate
    all_endpoints = list(dict.fromkeys(all_endpoints))

    # Store LLM data in results for use in run_api_tests
    if llm_data:
        results['llm_data'] = llm_data
        results['discovery_used_llm'] = True

    if all_endpoints:
        results['steps'][-1]['status'] = 'completed'
        results['steps'][-1]['message'] = f"Found {len(all_endpoints)} endpoint(s) via: {', '.join(discovery_method)}"
        results['discovered_endpoints'] = all_endpoints
    else:
        results['steps'][-1]['status'] = 'completed'
        results['steps'][-1]['message'] = 'No endpoints discovered — will run basic connectivity tests'
        results['warnings'].append('Could not auto-discover endpoints; running generic tests only')

    # STEP 7: Run API tests
    results['steps'].append({
        'name': 'Running API tests',
        'status': 'in_progress'
    })

    if endpoint:
        test_results = run_api_tests(endpoint, all_endpoints, feature_files, llm_data=llm_data)

        # Scoring is 100% based on endpoints
        # Base connectivity = 20pts, each endpoint tested = remaining 80pts split equally
        base_score = 0
        endpoint_score = 0

        if test_results['server_reachable']:
            base_score = 20

        ep_tests = test_results.get('endpoint_tests', [])
        if ep_tests:
            points_per_endpoint = 80 / len(ep_tests)
            for ep in ep_tests:
                if ep['status'] == 'passed':
                    endpoint_score += points_per_endpoint
        else:
            # No endpoints found at all — give remaining based on basic tests
            if test_results['passed'] > 0:
                endpoint_score = 30  # partial credit for server being up

        results['final_score'] = round(base_score + endpoint_score, 2)
        results['steps'][-1]['status'] = 'completed'
        results['steps'][-1]['message'] = f"Tests: {test_results['passed']}/{test_results['total']} passed"
        results['test_results'] = test_results

        if test_results['failed'] > 0:
            results['warnings'].append(f"{test_results['failed']} test(s) failed")
    else:
        results['steps'][-1]['status'] = 'failed'
        results['steps'][-1]['message'] = 'Could not determine API endpoint from docker-compose'
        results['errors'].append('Failed to extract endpoint from docker-compose')

    # STEP 8: Cleanup
    results['steps'].append({
        'name': 'Cleaning up',
        'status': 'in_progress'
    })

    cleanup_docker(project_path)

    results['steps'][-1]['status'] = 'completed'
    results['steps'][-1]['message'] = 'Docker containers stopped and removed'

    # Final
    results['status'] = 'completed'
    results['final_score'] = round(results['final_score'], 2)
    execution_time = time.time() - start_time
    results['execution_time'] = f"{execution_time:.2f}s"

    report_filename = generate_detailed_report(results, team_id, timestamp, execution_time)
    results['report_filename'] = report_filename

    return results


# ─────────────────────────────────────────────
#  ENDPOINT DISCOVERY — METHOD 1: SWAGGER/OPENAPI
# ─────────────────────────────────────────────

def discover_endpoints_from_swagger(base_url):
    """
    Hit common Swagger/OpenAPI paths.
    If found, parse out all routes and return them as a list of path strings.
    Works for FastAPI (/openapi.json), Spring (/v3/api-docs), Express-swagger, etc.
    """

    swagger_paths = [
        '/openapi.json',
        '/api-docs',
        '/v3/api-docs',
        '/v2/api-docs',
        '/swagger.json',
        '/swagger/v1/swagger.json',
        '/docs/openapi.json',
    ]

    for path in swagger_paths:
        try:
            resp = requests.get(f"{base_url}{path}", timeout=5)
            if resp.status_code == 200:
                data = resp.json()
                # OpenAPI 3.x and Swagger 2.x both use 'paths'
                if 'paths' in data:
                    endpoints = list(data['paths'].keys())
                    print(f"✅ Found Swagger spec at {path} with {len(endpoints)} paths")
                    return endpoints
        except Exception:
            continue

    print("⚠️ No Swagger/OpenAPI spec found")
    return []


# ─────────────────────────────────────────────
#  ENDPOINT DISCOVERY — METHOD 0: LLM (Groq)
# ─────────────────────────────────────────────

def collect_source_code(project_path, max_chars=8000):
    """
    Intelligently collect source code from any project structure.
    Works regardless of nesting depth or folder names.
    Scores files by likelihood of containing API route definitions.
    Sends highest-value files to LLM first.
    """
    SKIP_DIRS = {'node_modules', 'dist', 'build', '__pycache__', 'venv', 'env',
                 '.git', 'target', '.next', 'coverage', '.idea', '.vscode',
                 'test', 'tests', '__tests__', 'migrations',
                 'assets', 'media', 'site-packages',
                 'Lib', 'Scripts', 'Include'}
    CODE_EXTS = {'.py', '.js', '.ts', '.java', '.go', '.rb', '.php', '.cs'}

    # Scoring — higher = more likely to have API routes
    HIGH_VALUE_NAMES  = {'server', 'app', 'main', 'index', 'api', 'router',
                         'routes', 'route', 'controller', 'controllers',
                         'handler', 'handlers', 'endpoints', 'views'}
    MEDIUM_VALUE_NAMES = {'user', 'users', 'auth', 'chat', 'chats', 'paper',
                          'papers', 'product', 'products', 'order', 'orders',
                          'account', 'profile', 'service', 'services'}

    scored_files = []  # (score, filepath)

    # Walk entire tree regardless of depth
    # Walk all subdirs to find actual code root
    for root, dirs, files in os.walk(project_path):
        skipped = [d for d in dirs if d in SKIP_DIRS]
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]

        for filename in files:
            ext = os.path.splitext(filename)[1].lower()
            if ext not in CODE_EXTS:
                continue

            filepath = os.path.join(root, filename)
            name_no_ext = os.path.splitext(filename)[0].lower()

            # Skip test files — they don't have routes
            if any(x in name_no_ext for x in ('test', 'spec', 'mock', 'fixture')):
                continue

            # Skip anything inside venv/site-packages regardless of dir name
            rel = os.path.relpath(os.path.join(root, filename), project_path)
            skip_reason = next((x for x in ('venv', 'site-packages', 'node_modules', '.git') if x in rel.lower()), None)
            if skip_reason:
                continue

            # Score the file
            score = 0
            if name_no_ext in HIGH_VALUE_NAMES:
                score = 100
            elif name_no_ext in MEDIUM_VALUE_NAMES:
                score = 50
            else:
                score = 10

            # Bonus: files closer to root are more likely to be entry points
            depth = root.replace(project_path, '').count(os.sep)
            score += max(0, 20 - (depth * 5))

            # Bonus: Python files get slight priority for FastAPI/Flask detection
            if ext == '.py':
                score += 5

            scored_files.append((score, filepath))

    # Sort by score descending — highest value files first
    scored_files.sort(key=lambda x: x[0], reverse=True)

    print(f"📁 Code files found: {len(scored_files)} total")

    if not scored_files:
        print(f"⚠️ No code files found anywhere under {project_path}")
        return ""

    # Collect top files up to max_chars
    collected = ""
    files_included = 0
    for score, filepath in scored_files:
        if len(collected) >= max_chars:
            break
        try:
            with open(filepath, 'r', encoding='utf-8', errors='ignore') as f:
                file_content = f.read()
            # Smart truncation — extract route-heavy sections first
            # Look for lines containing route decorators or definitions
            lines = file_content.split('\n')
            route_lines = []
            for i, line in enumerate(lines):
                if any(x in line for x in ['@app.', '@router.', '@api_router.', 'app.get(', 'app.post(', 'router.get(', 'router.post(', '@GetMapping', '@PostMapping', 'Route(', 'route(']):
                    start = max(0, i-2)
                    end = min(len(lines), i+15)
                    route_lines.extend(lines[start:end])
                    route_lines.append('...')

            # If we found routes use those, otherwise use start of file
            if route_lines:
                smart_content = '\n'.join(route_lines[:300])
            else:
                smart_content = file_content[:max_chars]
            
            rel_path = os.path.relpath(filepath, project_path)
            snippet = f"\n\n### FILE: {rel_path} ###\n{smart_content}"
            if len(collected) + len(snippet) <= max_chars or len(collected) == 0:
                collected += snippet
                files_included += 1
        except Exception:
            continue

    print(f"📝 Collected {files_included} files, {len(collected)} chars — top file: {os.path.relpath(scored_files[0][1], project_path) if scored_files else 'none'}")
    return collected



def llm_analyze_project(project_path):
    """
    Use Groq LLM to analyze project source code and return:
    - All API endpoints with method, path, description
    - Auth endpoint details (which path, what fields)
    - Suggested test body for each endpoint
    - Call order / dependencies

    Returns a dict or None if LLM unavailable/fails.
    Falls back to regex automatically if this returns None.
    """
    if not GROQ_AVAILABLE:
        return None

    source_code = collect_source_code(project_path)
    if not source_code.strip():
        print("⚠️ No source code collected for LLM analysis")
        return None

    prompt = f"""You are an API testing expert. Analyze the following source code and extract ALL API endpoints.

Return ONLY a valid JSON object with NO explanation, NO markdown, NO code blocks. Just raw JSON.

The JSON must follow this exact structure:
{{
  "endpoints": [
    {{
      "method": "GET",
      "path": "/api/users",
      "description": "Get all users",
      "requires_auth": true,
      "test_body": null
    }},
    {{
      "method": "POST",
      "path": "/api/auth/login",
      "description": "User login",
      "requires_auth": false,
      "test_body": {{"email": "test@test.com", "password": "Test@1234"}}
    }}
  ],
  "auth": {{
    "signup_path": "/api/auth/signup",
    "login_path": "/api/auth/login",
    "signup_body": {{"name": "Test User", "email": "test@test.com", "password": "Test@1234"}},
    "login_body": {{"email": "test@test.com", "password": "Test@1234"}},
    "token_field": "token"
  }},
  "call_order": ["/api/auth/signup", "/api/auth/login", "/api/users"]
}}

Rules:
- Include ALL endpoints you find, not just a few
- For auth.signup_path and auth.login_path, use null if not found
- test_body should be realistic data that would actually work
- call_order should list paths in the order they should be called (auth first, then dependent endpoints)
- requires_auth should be true for endpoints that need a Bearer token

SOURCE CODE:
{source_code}"""

    try:
        print("🤖 Sending source code to Groq LLM for analysis...")
        response = GROQ_CLIENT.chat.completions.create(
            model="llama-3.3-70b-versatile",
            messages=[{"role": "user", "content": prompt}],
            temperature=0.1,   # low temp = more deterministic JSON
            max_tokens=2000
        )

        raw = response.choices[0].message.content.strip()

        # Strip markdown code blocks if LLM wrapped it anyway
        raw = re.sub(r'^```(?:json)?\s*', '', raw)
        raw = re.sub(r'\s*```$', '', raw)

        result = json.loads(raw)
        endpoints = result.get('endpoints', [])
        print(f"✅ LLM found {len(endpoints)} endpoints")
        return result

    except json.JSONDecodeError as e:
        print(f"⚠️ LLM returned invalid JSON: {e} — falling back to regex")
        return None
    except Exception as e:
        print(f"⚠️ LLM analysis failed: {e} — falling back to regex")
        return None


# ─────────────────────────────────────────────
#  ENDPOINT DISCOVERY — METHOD 2: SOURCE CODE SCAN (regex fallback)
# ─────────────────────────────────────────────

def discover_endpoints_from_source(project_path):
    """
    Scan project source files for route/endpoint definitions.
    Supports: Flask, FastAPI (Python), Express/Node.js, Spring Boot (Java).
    Returns a list of endpoint path strings like ['/users', '/api/v1/orders', ...]
    """

    endpoints = []

    # Patterns per framework
    patterns = [
        # Flask:  @app.route('/path') or @blueprint.route('/path')
        (r'\.route\(["\']([^"\']+)["\']', ['*.py']),

        # FastAPI: @app.get('/path'), @router.post('/path'), etc.
        (r'@(?:app|router)\.\w+\(["\']([^"\']+)["\']', ['*.py']),

        # Express: app.get('/path'), router.post('/path'), app.use('/path')
        (r'(?:app|router)\.(?:get|post|put|patch|delete|use)\s*\(\s*["\']([^"\']+)["\']', ['*.js', '*.ts']),

        # Spring Boot: @GetMapping("/path"), @RequestMapping("/path"), @PostMapping etc.
        (r'@(?:Get|Post|Put|Delete|Patch|Request)Mapping\s*\(\s*(?:value\s*=\s*)?["\']([^"\']+)["\']', ['*.java']),
    ]

    SKIP_DIRS = {'node_modules', 'dist', 'build', '__pycache__', 'venv', '.git', 'target'}

    for root, dirs, files in os.walk(project_path):
        skipped = [d for d in dirs if d in SKIP_DIRS]
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]

        for filename in files:
            filepath = os.path.join(root, filename)

            # Determine which patterns apply to this file type
            applicable_patterns = []
            for pattern, extensions in patterns:
                for ext in extensions:
                    if filename.endswith(ext.replace('*', '')):
                        applicable_patterns.append(pattern)
                        break

            if not applicable_patterns:
                continue

            try:
                with open(filepath, 'r', encoding='utf-8', errors='ignore') as f:
                    content = f.read()

                for pattern in applicable_patterns:
                    matches = re.findall(pattern, content)
                    for match in matches:
                        # Normalize: must start with /, skip if it looks like a variable
                        if not match.startswith('/'):
                            match = '/' + match
                        # Skip obvious non-routes like '/' alone or dynamic placeholders only
                        if match and '<' not in match or match.startswith('/api') or match.startswith('/v'):
                            if match not in endpoints:
                                endpoints.append(match)

            except Exception:
                continue

    print(f"🔍 Source scan found {len(endpoints)} route(s): {endpoints[:10]}")
    return endpoints


# ─────────────────────────────────────────────
#  FEATURE FILE PARSER
# ─────────────────────────────────────────────

def parse_feature_files(feature_files):
    """
    Parse .feature files to extract endpoint definitions with method + path + body.
    Returns list of dicts: {method, path, body, name}

    Supports patterns like:
      Given url 'http://...'
      Given path '/add'
      And request { "a": 1, "b": 2 }
      When method post
    """
    endpoint_tests = []

    for feature_file in feature_files:
        try:
            with open(feature_file, 'r', encoding='utf-8', errors='ignore') as f:
                content = f.read()

            # Split into scenarios
            scenarios = re.split(r'\bScenario\b', content, flags=re.IGNORECASE)

            for scenario in scenarios[1:]:  # skip the feature header
                # Get scenario name from first line
                name_match = re.match(r'[:\s]*(.+)', scenario.strip())
                scenario_name = name_match.group(1).strip() if name_match else 'Unnamed scenario'

                # Extract method
                method_match = re.search(r'(?:When|And)\s+method\s+(\w+)', scenario, re.IGNORECASE)
                method = method_match.group(1).upper() if method_match else 'GET'

                # Extract path — could be 'Given path' or inside 'Given url'
                path = None
                path_match = re.search(r'(?:Given|And|When)\s+path\s+["\']([^"\']+)["\']', scenario, re.IGNORECASE)
                if path_match:
                    path = path_match.group(1)
                else:
                    # Try extracting from full url line
                    url_match = re.search(r'(?:Given|And)\s+url\s+["\']([^"\']+)["\']', scenario, re.IGNORECASE)
                    if url_match:
                        full_url = url_match.group(1)
                        # Extract just the path part
                        path_part = re.sub(r'https?://[^/]+', '', full_url)
                        path = path_part if path_part else '/'

                if not path:
                    continue

                # Normalize path
                if not path.startswith('/'):
                    path = '/' + path

                # Extract request body if present
                body = None
                body_match = re.search(r'(?:And|Given|When)\s+request\s+(\{[^}]+\})', scenario, re.IGNORECASE)
                if body_match:
                    try:
                        body = json.loads(body_match.group(1))
                    except Exception:
                        body = None

                endpoint_tests.append({
                    'method': method,
                    'path': path,
                    'body': body,
                    'name': scenario_name,
                    'source': 'feature_file'
                })

        except Exception as e:
            print(f"⚠️ Error parsing feature file {feature_file}: {e}")
            continue

    print(f"📋 Parsed {len(endpoint_tests)} test cases from .feature files")
    return endpoint_tests


# ─────────────────────────────────────────────
#  AUTO-AUTH — detect login/signup and get token
# ─────────────────────────────────────────────

def attempt_auto_auth(base_url, discovered_endpoints, llm_auth=None):
    """
    Try to auto-authenticate.
    Priority: LLM-provided auth details → common signup paths → common login paths
    Returns (token, path, method) or (None, None, None)
    """

    # Try multiple body formats since different frameworks expect different fields
    dummy_variants = [
        {
            "name": "EvalBot Tester",
            "email": f"evalbot_{int(time.time())}@hackeval.test",
            "password": "EvalBot@12345",
            "username": f"evalbot_{int(time.time())}"
        },
        {
            "name": "EvalBot Tester",
            "email": f"evalbot_{int(time.time())}@hackeval.test",
            "password": "EvalBot@12345"
        },
        {
            "username": f"evalbot_{int(time.time())}",
            "email": f"evalbot_{int(time.time())}@hackeval.test",
            "password": "EvalBot@12345"
        },
        {
            "email": f"evalbot_{int(time.time())}@hackeval.test",
            "password": "EvalBot@12345"
        }
    ]
    dummy_user = dummy_variants[0]

    # ── Priority 1: Use LLM-provided auth details ──
    if llm_auth:
        signup_path = llm_auth.get('signup_path')
        login_path  = llm_auth.get('login_path')
        signup_body = llm_auth.get('signup_body') or dummy_variants[1]
        login_body  = llm_auth.get('login_body')
        token_field = llm_auth.get('token_field', 'token')

        # Build list of paths to try with LLM body — include /api prefix variant
        llm_signup_paths = []
        if signup_path:
            llm_signup_paths.append(signup_path)
            # Also try with /api prefix
            if not signup_path.startswith('/api'):
                llm_signup_paths.append('/api' + signup_path)
            else:
                # Also try without /api prefix
                llm_signup_paths.append(signup_path.replace('/api', '', 1))

        for sp in llm_signup_paths:
            try:
                resp = requests.post(
                    f"{base_url}{sp}", json=signup_body,
                    headers={'Content-Type': 'application/json'}, timeout=5
                )
                if resp.status_code in (200, 201):
                    data = resp.json()
                    token = _extract_token(data) or data.get(token_field)
                    if token:
                        print(f"🤖🔑 LLM-guided signup success at {sp}")
                        return token, sp, 'llm-signup'
            except Exception:
                continue

        # Try login paths with LLM body
        llm_login_paths = []
        if login_path:
            llm_login_paths.append(login_path)
            if not login_path.startswith('/api'):
                llm_login_paths.append('/api' + login_path)

        if login_body:
            for lp in llm_login_paths:
                try:
                    resp = requests.post(
                        f"{base_url}{lp}", json=login_body,
                        headers={'Content-Type': 'application/json'}, timeout=5
                    )
                    if resp.status_code in (200, 201):
                        data = resp.json()
                        token = _extract_token(data) or data.get(token_field)
                        if token:
                            print(f"🤖🔑 LLM-guided login success at {lp}")
                            return token, lp, 'llm-login'
                except Exception:
                    continue

    # ── Priority 2: Generic signup/login path guessing ──

    # Common auth endpoint patterns to try
    signup_paths = [
        '/auth/signup', '/auth/register', '/api/auth/signup', '/api/auth/register',
        '/register', '/signup', '/api/register', '/api/signup',
        '/user/register', '/users/register', '/api/users/register',
        '/account/register', '/api/account/register'
    ]
    login_paths = [
        '/auth/login', '/api/auth/login', '/login', '/api/login',
        '/auth/signin', '/api/auth/signin', '/signin',
        '/user/login', '/users/login', '/api/users/login',
        '/account/login', '/api/account/login'
    ]

    # ── Priority 0: Use Swagger/discovered endpoints for auth paths ──
    if discovered_endpoints:
        discovered_lower = [e.lower() for e in discovered_endpoints]
        for ep in discovered_endpoints:
            ep_lower = ep.lower()
            if any(x in ep_lower for x in ('signup', 'register')):
                if ep not in signup_paths:
                    signup_paths.insert(0, ep)
                # Also try with /api prefix if not already there
                api_ep = '/api' + ep if not ep.startswith('/api') else ep
                if api_ep not in signup_paths:
                    signup_paths.insert(1, api_ep)
            elif any(x in ep_lower for x in ('login', 'signin')):
                if ep not in login_paths:
                    login_paths.insert(0, ep)
                api_ep = '/api' + ep if not ep.startswith('/api') else ep
                if api_ep not in login_paths:
                    login_paths.insert(1, api_ep)

        signup_paths = sorted(signup_paths, key=lambda p: 0 if p.lower() in discovered_lower else 1)
        login_paths  = sorted(login_paths,  key=lambda p: 0 if p.lower() in discovered_lower else 1)

    token = None

    # ── Try signup first ──
    for path in signup_paths:
        url = f"{base_url}{path}"
        for dummy in dummy_variants:
            try:
                resp = requests.post(url, json=dummy,
                                     headers={'Content-Type': 'application/json'}, timeout=5)
                if resp.status_code in (200, 201):
                    data = resp.json()
                    token = _extract_token(data)
                    if token:
                        print(f"🔑 Auto-auth SUCCESS via signup at {path}")
                        return token, path, 'signup'
                elif resp.status_code == 422:
                    continue  # try next body variant
                else:
                    break  # 404 etc — no point trying other variants
            except Exception:
                break

    # ── Try login with same dummy creds ──
    login_payload = {
        "email": dummy_user["email"],
        "password": dummy_user["password"],
        "username": dummy_user["username"]
    }
    for path in login_paths:
        url = f"{base_url}{path}"
        try:
            resp = requests.post(url, json=login_payload,
                                 headers={'Content-Type': 'application/json'}, timeout=5)
            if resp.status_code in (200, 201):
                data = resp.json()
                token = _extract_token(data)
                if token:
                    print(f"🔑 Auto-auth SUCCESS via login at {path}")
                    return token, path, 'login'
        except Exception:
            continue

    print("⚠️ Auto-auth failed — will test endpoints without token")
    return None, None, None


def _extract_token(response_data):
    """
    Try to find a JWT/Bearer token in a login/signup response.
    Handles common patterns: {token}, {access_token}, {data: {token}}, {auth: {token}} etc.
    """
    if not isinstance(response_data, dict):
        return None

    # Direct keys
    for key in ('token', 'access_token', 'accessToken', 'jwt', 'auth_token', 'authToken', 'id_token'):
        if key in response_data and isinstance(response_data[key], str):
            return response_data[key]

    # Nested one level: {data: {token: ...}}, {auth: {token: ...}}, {user: {token: ...}}
    for wrapper in ('data', 'auth', 'user', 'result', 'payload'):
        if wrapper in response_data and isinstance(response_data[wrapper], dict):
            nested = response_data[wrapper]
            for key in ('token', 'access_token', 'accessToken', 'jwt'):
                if key in nested and isinstance(nested[key], str):
                    return nested[key]

    return None


# ─────────────────────────────────────────────
#  API TESTING — feature-file-aware + auto-auth + all HTTP methods
# ─────────────────────────────────────────────

def run_api_tests(base_url, discovered_endpoints, feature_files, llm_data=None):
    """
    Flow:
    1. Baseline checks (server reachable, response time)
    2. Auto-auth — uses LLM auth data if available, else tries common paths
    3. Feature file mode  → parse .feature for exact method/path/body, test with token
       LLM mode           → use LLM endpoints + bodies + call order, test with token
       Auto mode          → use discovered endpoints, try all methods, use token if available
    PASS = 200-399  |  WARNING = 404 on root  |  FAIL = 400+ or unreachable
    """

    print(f"📡 Testing base URL: {base_url}")

    all_tests    = []   # baseline checks
    auth_tests   = []   # auth attempt results
    endpoint_tests = [] # per-endpoint results
    passed = 0
    failed = 0
    server_reachable = False
    auth_token = None

    # ── BASELINE 1: Server reachability ──
    try:
        resp = requests.get(base_url, timeout=5)
        code = resp.status_code
        server_reachable = True

        if code < 400:
            all_tests.append({
                'name': 'Server is reachable',
                'status': 'passed',
                'detail': f'✅ {code} — Root endpoint responding'
            })
            passed += 1
        elif code == 404:
            # Server IS up, just no root route — warning not failure
            all_tests.append({
                'name': 'Server is reachable (no root route)',
                'status': 'warning',
                'detail': f'⚠️ 404 — Server is running but root path has no endpoint (this is normal for APIs)'
            })
            # Don't count as pass OR fail — just informational
        else:
            all_tests.append({
                'name': 'Server is reachable',
                'status': 'failed',
                'detail': f'💥 {code} — Server error on root path'
            })
            failed += 1

    except Exception:
        all_tests.append({
            'name': 'Server is reachable',
            'status': 'failed',
            'detail': '❌ No response — server is not running or unreachable'
        })
        failed += 1

    # ── BASELINE 2: Response time ──
    try:
        start = time.time()
        requests.get(base_url, timeout=5)
        duration = time.time() - start
        if duration < 2:
            all_tests.append({
                'name': f'Response time acceptable ({duration:.2f}s)',
                'status': 'passed',
                'detail': f'{duration:.2f}s < 2s threshold'
            })
            passed += 1
        else:
            all_tests.append({
                'name': f'Response time too slow ({duration:.2f}s)',
                'status': 'failed',
                'detail': f'{duration:.2f}s exceeds 2s threshold'
            })
            failed += 1
    except Exception:
        pass

    # ── AUTO-AUTH: Use LLM auth data if available, else try common paths ──
    auth_token, auth_path, auth_method = attempt_auto_auth(
        base_url, discovered_endpoints, llm_auth=llm_data.get('auth') if llm_data else None
    )

    if auth_token:
        auth_tests.append({
            'name': f'Auto-auth ({auth_method} at {auth_path})',
            'status': 'passed',
            'detail': '🔑 Successfully obtained Bearer token — protected endpoints will be tested with auth'
        })
        passed += 1
    else:
        auth_tests.append({
            'name': 'Auto-auth attempt',
            'status': 'warning',
            'detail': '⚠️ Could not obtain auth token — endpoints requiring authentication may show 401'
        })

    # ── DECIDE: feature file mode > LLM mode > auto mode ──
    test_mode = 'auto'
    feature_cases = []

    if feature_files:
        feature_cases = parse_feature_files(feature_files)
        if feature_cases:
            test_mode = 'feature'
            print(f"✅ Feature file mode — {len(feature_cases)} test cases")
    elif llm_data and llm_data.get('endpoints'):
        test_mode = 'llm'
        print(f"🤖 LLM mode — {len(llm_data['endpoints'])} endpoints with smart bodies")

    # ── FEATURE FILE MODE ──
    if test_mode == 'feature':
        for case in feature_cases:
            method = case['method']
            path   = case['path']
            body   = case['body']
            name   = case['name']
            url    = f"{base_url}{path}"

            result = _call_endpoint(method, url, body, token=auth_token)
            status = 'passed' if result['reachable'] and result['status_code'] < 400 else 'failed'

            if status == 'passed':
                passed += 1
            else:
                failed += 1

            endpoint_tests.append({
                'name': f"{method} {path}",
                'scenario': name,
                'status': status,
                'status_code': result['status_code'],
                'detail': result['detail'],
                'body_sent': json.dumps(body) if body else 'empty',
                'auth_used': bool(auth_token),
                'source': 'feature_file'
            })

    # ── LLM MODE: use LLM-generated endpoints + smart bodies + call order ──
    elif test_mode == 'llm':
        llm_endpoints = llm_data.get('endpoints', [])

        # Respect call order if LLM provided it
        call_order = llm_data.get('call_order', [])
        if call_order:
            order_map = {p: i for i, p in enumerate(call_order)}
            llm_endpoints = sorted(
                llm_endpoints,
                key=lambda e: order_map.get(e.get('path', ''), 999)
            )

        # Track dynamic IDs from responses for chaining
        # e.g. after POST /chats returns {id: 123}, subsequent calls can use it
        dynamic_ids = {}

        for ep in llm_endpoints[:15]:
            method      = ep.get('method', 'GET').upper()
            path        = ep.get('path', '')
            description = ep.get('description', '')
            test_body   = ep.get('test_body')
            req_auth    = ep.get('requires_auth', False)

            if not path:
                continue

            # Replace dynamic path params with captured IDs if available
            # e.g. /chats/{id} → /chats/123
            resolved_path = path
            for placeholder, value in dynamic_ids.items():
                resolved_path = re.sub(
                    rf'\{{{placeholder}\}}|:{placeholder}',
                    str(value), resolved_path
                )

            url = f"{base_url}{resolved_path}"

            # Use token if endpoint requires auth
            token_to_use = auth_token if req_auth else None

            # Try endpoint, if 404 retry with /api prefix
            result = _call_endpoint(method, url, test_body, token=token_to_use)
            if result['status_code'] == 404 and not resolved_path.startswith('/api'):
                api_url = f"{base_url}/api{resolved_path}"
                api_result = _call_endpoint(method, api_url, test_body, token=token_to_use)
                if api_result['status_code'] != 404:
                    result = api_result
                    resolved_path = '/api' + resolved_path
            status = 'passed' if result['reachable'] and result['status_code'] < 400 else 'failed'

            if status == 'passed':
                passed += 1
                # Try to capture any IDs from response for chaining
                try:
                    resp_data = result.get('response_data', {})
                    if isinstance(resp_data, dict):
                        for key in ('id', '_id', 'chatId', 'userId', 'paperId', 'chat_id', 'user_id'):
                            if key in resp_data:
                                dynamic_ids[key.replace('Id', '').replace('_id', '')] = resp_data[key]
                except Exception:
                    pass
            else:
                failed += 1

            endpoint_tests.append({
                'name': f"{method} {resolved_path}",
                'scenario': description,
                'status': status,
                'status_code': result['status_code'],
                'detail': result['detail'],
                'body_sent': json.dumps(test_body) if test_body else 'empty',
                'auth_used': bool(token_to_use),
                'source': 'llm'
            })

    # ── AUTO-DISCOVERY MODE (fallback) ──
    else:
        paths_to_test = discovered_endpoints[:15] if discovered_endpoints else []
        if not paths_to_test:
            paths_to_test = ['/health', '/api/health', '/status', '/ping', '/api', '/']

        for path in paths_to_test:
            url = f"{base_url}{path}"

            get_result = _call_endpoint('GET', url, None, token=auth_token)
            get_status = 'passed' if get_result['reachable'] and get_result['status_code'] < 400 else 'failed'

            if get_status == 'passed':
                passed += 1
            else:
                failed += 1

            endpoint_tests.append({
                'name': f"GET {path}",
                'status': get_status,
                'status_code': get_result['status_code'],
                'detail': get_result['detail'],
                'body_sent': 'empty',
                'auth_used': bool(auth_token),
                'source': 'auto'
            })

            # 405 = endpoint exists, wrong method — try POST
            if get_result['reachable'] and get_result['status_code'] == 405:
                post_result = _call_endpoint('POST', url, {}, token=auth_token)
                post_status = 'passed' if post_result['reachable'] and post_result['status_code'] < 400 else 'failed'

                if post_status == 'passed':
                    passed += 1
                else:
                    failed += 1

                endpoint_tests.append({
                    'name': f"POST {path}",
                    'status': post_status,
                    'status_code': post_result['status_code'],
                    'detail': post_result['detail'] + ' (GET→405, retried as POST)',
                    'body_sent': '{}',
                    'auth_used': bool(auth_token),
                    'source': 'auto'
                })

    print(f"✅ Tests done: {passed} passed, {failed} failed | Mode: {test_mode} | Auth: {'yes' if auth_token else 'no'}")

    mode_labels = {
        'feature': 'Feature file — precise testing',
        'llm':     'LLM-powered smart testing',
        'auto':    'Auto endpoint discovery'
    }

    return {
        'passed': passed,
        'failed': failed,
        'total': passed + failed,
        'server_reachable': server_reachable,
        'auth_obtained': bool(auth_token),
        'test_mode': test_mode,
        'baseline_tests': all_tests,
        'auth_tests': auth_tests,
        'endpoint_tests': endpoint_tests,
        'test_details': all_tests + auth_tests + endpoint_tests,
        'method': mode_labels.get(test_mode, 'Auto endpoint discovery')
    }


def _call_endpoint(method, url, body, token=None):
    """
    Make a single HTTP call with optional Bearer token.
    Returns dict with reachable, status_code, detail.
    Any response (even 400) = endpoint exists.
    Only connection error = truly unreachable.
    """
    try:
        headers = {'Content-Type': 'application/json'}
        if token:
            headers['Authorization'] = f'Bearer {token}'

        if method == 'GET':
            resp = requests.get(url, headers=headers, timeout=5)
        elif method == 'POST':
            resp = requests.post(url, json=body, headers=headers, timeout=5)
        elif method == 'PUT':
            resp = requests.put(url, json=body, headers=headers, timeout=5)
        elif method == 'DELETE':
            resp = requests.delete(url, headers=headers, timeout=5)
        elif method == 'PATCH':
            resp = requests.patch(url, json=body, headers=headers, timeout=5)
        else:
            resp = requests.get(url, headers=headers, timeout=5)

        code = resp.status_code

        # Try to capture response JSON for ID chaining
        try:
            resp_data = resp.json()
        except Exception:
            resp_data = {}

        if code < 300:
            detail = f'✅ {code} — Success'
        elif code < 400:
            detail = f'↩️ {code} — Redirect'
        elif code == 400:
            detail = f'⚠️ {code} — Bad Request (endpoint exists, needs correct input)'
        elif code == 401:
            detail = f'🔒 {code} — Unauthorized (endpoint exists, needs auth)'
        elif code == 403:
            detail = f'🔒 {code} — Forbidden (endpoint exists, insufficient permissions)'
        elif code == 404:
            detail = f'❌ {code} — Not Found'
        elif code == 405:
            detail = f'↔️ {code} — Method Not Allowed (endpoint exists, wrong HTTP method)'
        elif code == 422:
            detail = f'⚠️ {code} — Unprocessable Entity (endpoint exists, needs valid input)'
        elif code >= 500:
            detail = f'💥 {code} — Server Error'
        else:
            detail = f'{code}'

        return {'reachable': True, 'status_code': code, 'detail': detail, 'response_data': resp_data}

    except requests.exceptions.ConnectionError:
        return {'reachable': False, 'status_code': 0, 'detail': '❌ Connection refused — server not running', 'response_data': {}}
    except requests.exceptions.Timeout:
        return {'reachable': False, 'status_code': 0, 'detail': '⏱️ Timeout — server took too long to respond', 'response_data': {}}
    except Exception as e:
        return {'reachable': False, 'status_code': 0, 'detail': f'❌ Error: {str(e)}', 'response_data': {}}


# ─────────────────────────────────────────────
#  REPORT GENERATION
# ─────────────────────────────────────────────

def generate_detailed_report(results, team_id, timestamp, execution_time):
    """Generate beautiful HTML report"""

    html_content = f"""
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Evaluation Report - {team_id}</title>
    <style>
        * {{
            margin: 0;
            padding: 0;
            box-sizing: border-box;
        }}

        body {{
            font-family: 'Segoe UI', Tahoma, Geneva, Verdana, sans-serif;
            background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
            padding: 40px 20px;
            color: #333;
        }}

        .container {{
            max-width: 900px;
            margin: 0 auto;
            background: white;
            border-radius: 20px;
            box-shadow: 0 20px 60px rgba(0,0,0,0.3);
            padding: 50px;
        }}

        .header {{
            text-align: center;
            border-bottom: 3px solid #667eea;
            padding-bottom: 30px;
            margin-bottom: 40px;
        }}

        h1 {{
            color: #667eea;
            font-size: 2.5em;
            margin-bottom: 10px;
        }}

        .meta {{
            color: #666;
            font-size: 0.9em;
            line-height: 1.6;
        }}

        .score-section {{
            text-align: center;
            padding: 40px;
            background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
            color: white;
            border-radius: 15px;
            margin-bottom: 40px;
        }}

        .score-value {{
            font-size: 5em;
            font-weight: bold;
            margin: 20px 0;
        }}

        .score-label {{
            font-size: 1.3em;
            opacity: 0.9;
        }}

        .section {{
            margin-bottom: 40px;
        }}

        .section-title {{
            font-size: 1.5em;
            color: #667eea;
            margin-bottom: 20px;
            padding-bottom: 10px;
            border-bottom: 2px solid #e0e0e0;
        }}

        .step {{
            padding: 20px;
            margin-bottom: 15px;
            background: #f8f9ff;
            border-radius: 10px;
            border-left: 5px solid #e0e0e0;
        }}

        .step.completed {{
            border-left-color: #4caf50;
        }}

        .step.failed {{
            border-left-color: #f44336;
        }}

        .step-name {{
            font-weight: bold;
            font-size: 1.1em;
            margin-bottom: 5px;
        }}

        .step-message {{
            color: #666;
        }}

        .test-detail {{
            padding: 12px 20px;
            margin: 8px 0;
            background: white;
            border-radius: 8px;
            display: flex;
            align-items: center;
        }}

        .test-detail.passed {{
            border-left: 4px solid #4caf50;
        }}

        .test-detail.failed {{
            border-left: 4px solid #f44336;
        }}

        .icon {{
            margin-right: 15px;
            font-size: 1.3em;
        }}

        code {{
            background: #f4f4f4;
            padding: 2px 6px;
            border-radius: 4px;
            font-size: 0.9em;
        }}

        .error-box {{
            background: #fff3cd;
            border: 2px solid #ffc107;
            border-radius: 10px;
            padding: 20px;
            margin: 20px 0;
        }}

        .error-title {{
            font-weight: bold;
            color: #856404;
            margin-bottom: 10px;
            font-size: 1.1em;
        }}

        .error-list {{
            list-style: none;
            color: #856404;
        }}

        .error-list li {{
            padding: 5px 0;
        }}

        .info-box {{
            background: #e3f2fd;
            border: 2px solid #2196f3;
            border-radius: 10px;
            padding: 20px;
            margin: 20px 0;
        }}

        .info-title {{
            font-weight: bold;
            color: #0d47a1;
            margin-bottom: 10px;
            font-size: 1.1em;
        }}

        .footer {{
            text-align: center;
            padding-top: 30px;
            margin-top: 40px;
            border-top: 2px solid #e0e0e0;
            color: #666;
        }}

        .badge {{
            display: inline-block;
            padding: 5px 15px;
            border-radius: 20px;
            font-size: 0.9em;
            font-weight: bold;
            margin: 5px;
        }}

        .badge-success {{
            background: #d4edda;
            color: #155724;
        }}

        .badge-warning {{
            background: #fff3cd;
            color: #856404;
        }}
    </style>
</head>
<body>
    <div class="container">
        <div class="header">
            <h1>📊 Hackathon Evaluation Report</h1>
            <div class="meta">
                <p><strong>Team:</strong> {team_id}</p>
                <p><strong>Evaluation ID:</strong> {results['evaluation_id']}</p>
                <p><strong>Timestamp:</strong> {results['timestamp']}</p>
                <p><strong>Execution Time:</strong> {execution_time:.2f}s</p>
            </div>
        </div>

        <div class="score-section">
            <div class="score-label">Overall Functionality Score</div>
            <div class="score-value">{results['final_score']}</div>
            <div class="score-label">out of 100</div>
        </div>
"""

    # Discovered endpoints info
    if results.get('discovered_endpoints'):
        html_content += """
        <div class="info-box">
            <div class="info-title">🔍 Auto-Discovered Endpoints:</div>
            <ul class="error-list" style="color: #0d47a1;">
"""
        for ep in results['discovered_endpoints']:
            html_content += f"                <li>• {ep}</li>\n"
        html_content += """
            </ul>
        </div>
"""

    # Feature files info
    if results.get('feature_files_found'):
        html_content += """
        <div class="info-box">
            <div class="info-title">✅ Feature Test Files Found (Precise Testing Mode):</div>
            <ul class="error-list" style="color: #0d47a1;">
"""
        for file in results['feature_files_found']:
            html_content += f"                <li>• {file}</li>\n"
        html_content += """
            </ul>
        </div>
"""

    # Errors
    if results.get('errors'):
        html_content += """
        <div class="error-box">
            <div class="error-title">⚠️ Errors Detected:</div>
            <ul class="error-list">
"""
        for error in results['errors']:
            html_content += f"                <li>• {error}</li>\n"
        html_content += """
            </ul>
        </div>
"""

    # Warnings
    if results.get('warnings'):
        html_content += """
        <div class="error-box" style="background: #e3f2fd; border-color: #2196f3;">
            <div class="error-title" style="color: #0d47a1;">💡 Warnings:</div>
            <ul class="error-list" style="color: #0d47a1;">
"""
        for warning in results['warnings']:
            html_content += f"                <li>• {warning}</li>\n"
        html_content += """
            </ul>
        </div>
"""

    # Evaluation steps
    html_content += """
        <div class="section">
            <h2 class="section-title">Evaluation Steps</h2>
"""

    for step in results['steps']:
        status_class = step['status']
        icon = '✅' if step['status'] == 'completed' else ('❌' if step['status'] == 'failed' else '⏳')

        html_content += f"""
            <div class="step {status_class}">
                <div class="step-name">{icon} {step['name']}</div>
                <div class="step-message">{step.get('message', '')}</div>
            </div>
"""

    html_content += """
        </div>
"""

    # Test results — detailed
    if results.get('test_results'):
        tr = results['test_results']
        test_mode = tr.get('test_mode', 'auto')
        mode_label = '📋 Feature file — precise testing' if test_mode == 'feature' else ('🤖 LLM-powered smart testing' if test_mode == 'llm' else '🔍 Auto endpoint discovery')
        mode_color = '#1b5e20' if test_mode == 'feature' else ('#4a148c' if test_mode == 'llm' else '#0d47a1')
        mode_bg    = '#e8f5e9' if test_mode == 'feature' else ('#f3e5f5' if test_mode == 'llm' else '#e3f2fd')

        html_content += f"""
        <div class="section">
            <h2 class="section-title">
                Test Results
                <span class="badge badge-success">{tr['passed']} Passed</span>
                <span class="badge badge-warning">{tr['failed']} Failed</span>
            </h2>
            <div style="background:{mode_bg}; border-radius:8px; padding:10px 16px; margin-bottom:16px; color:{mode_color}; font-weight:600;">
                Testing mode: {mode_label}
            </div>
"""

        # Baseline tests
        if tr.get('baseline_tests'):
            html_content += '<h4 style="color:#555; margin:16px 0 8px;">⚙️ Baseline Checks</h4>'
            for t in tr['baseline_tests']:
                if t['status'] == 'warning':
                    icon = '⚠️'
                    border = '#ff9800'
                    bg = '#fff8e1'
                else:
                    icon = '✅' if t['status'] == 'passed' else '❌'
                    border = '#4caf50' if t['status'] == 'passed' else '#f44336'
                    bg = 'white'
                detail = t.get('detail', '')
                html_content += f"""
            <div class="test-detail {t['status']}" style="flex-direction:column; align-items:flex-start; border-left-color:{border}; background:{bg};">
                <div><span class="icon">{icon}</span><strong>{t['name']}</strong></div>
                <div style="margin-left:38px; color:#666; font-size:0.9em;">{detail}</div>
            </div>
"""

        # Auth tests
        if tr.get('auth_tests'):
            html_content += '<h4 style="color:#555; margin:20px 0 8px;">🔑 Authentication</h4>'
            for t in tr['auth_tests']:
                if t['status'] == 'warning':
                    icon, border, bg = '⚠️', '#ff9800', '#fff8e1'
                elif t['status'] == 'passed':
                    icon, border, bg = '✅', '#4caf50', 'white'
                else:
                    icon, border, bg = '❌', '#f44336', 'white'
                detail = t.get('detail', '')
                html_content += f"""
            <div class="test-detail {t['status']}" style="flex-direction:column; align-items:flex-start; border-left-color:{border}; background:{bg};">
                <div><span class="icon">{icon}</span><strong>{t['name']}</strong></div>
                <div style="margin-left:38px; color:#666; font-size:0.9em;">{detail}</div>
            </div>
"""

        # Endpoint tests
        if tr.get('endpoint_tests'):
            html_content += '<h4 style="color:#555; margin:20px 0 8px;">🔌 Endpoint Tests</h4>'
            for ep in tr['endpoint_tests']:
                icon = '✅' if ep['status'] == 'passed' else '❌'
                detail = ep.get('detail', '')
                body_sent = ep.get('body_sent', '')
                scenario = ep.get('scenario', '')
                auth_used = ep.get('auth_used', False)
                if ep.get('source') == 'feature_file':
                    source_badge = '<span style="background:#e3f2fd;color:#0d47a1;border-radius:4px;padding:2px 8px;font-size:0.8em;margin-left:8px;">feature file</span>'
                elif ep.get('source') == 'llm':
                    source_badge = '<span style="background:#f3e5f5;color:#4a148c;border-radius:4px;padding:2px 8px;font-size:0.8em;margin-left:8px;">🤖 LLM</span>'
                else:
                    source_badge = '<span style="background:#ede7f6;color:#311b92;border-radius:4px;padding:2px 8px;font-size:0.8em;margin-left:8px;">auto</span>'
                auth_badge = '<span style="background:#e8f5e9;color:#1b5e20;border-radius:4px;padding:2px 8px;font-size:0.8em;margin-left:4px;">🔑 auth</span>' if auth_used else ''

                html_content += f"""
            <div class="test-detail {ep['status']}" style="flex-direction:column; align-items:flex-start;">
                <div style="display:flex; align-items:center; width:100%;">
                    <span class="icon">{icon}</span>
                    <strong>{ep['name']}</strong>{source_badge}{auth_badge}
                </div>
                <div style="margin-left:38px; color:#666; font-size:0.9em;">{detail}</div>
                {'<div style="margin-left:38px; color:#888; font-size:0.85em;">Scenario: ' + scenario + '</div>' if scenario else ''}
                {'<div style="margin-left:38px; color:#888; font-size:0.85em;">Body sent: <code>' + body_sent + '</code></div>' if body_sent and body_sent != 'empty' else ''}
            </div>
"""
        elif not tr.get('baseline_tests'):
            html_content += '<p style="color:#888;">No endpoint tests were run.</p>'

        html_content += """
        </div>
"""

    # Footer
    html_content += f"""
        <div class="footer">
            <p><strong>Generated by Hackathon Evaluation System</strong></p>
            <p>Automated evaluation with Smart Endpoint Discovery</p>
            <p style="margin-top: 10px; font-size: 0.9em;">Status: {results['status'].upper()}</p>
        </div>
    </div>
</body>
</html>
"""

    report_filename = f"{team_id}_{timestamp}_report.html"
    report_path = os.path.join(REPORTS_FOLDER, report_filename)

    with open(report_path, 'w', encoding='utf-8') as f:
        f.write(html_content)

    json_path = os.path.join(REPORTS_FOLDER, f"{team_id}_{timestamp}_report.json")
    with open(json_path, 'w') as f:
        json.dump(results, f, indent=2)

    print(f"📄 Report generated: {report_path}")

    return report_filename


# ─────────────────────────────────────────────
#  HELPERS
# ─────────────────────────────────────────────

def find_feature_files(project_path):
    """Find .feature test files in project"""
    feature_files = []
    for root, dirs, files in os.walk(project_path):
        dirs[:] = [d for d in dirs if d not in ['node_modules', 'dist', 'build', '__pycache__', 'venv']]
        for file in files:
            if file.endswith('.feature'):
                feature_files.append(os.path.join(root, file))
    return feature_files


def extract_endpoint_from_docker_compose(docker_file_path):
    """Extract API base URL from docker-compose.yaml — skips DB/cache services"""
    try:
        import yaml
        with open(docker_file_path, 'r') as f:
            compose = yaml.safe_load(f)

        services = compose.get('services', {})
        if not services:
            return None

        # Services that are NOT the API — skip these
        SKIP_NAMES = {'mongo', 'mongodb', 'mysql', 'postgres', 'postgresql',
                      'redis', 'rabbitmq', 'kafka', 'zookeeper', 'db', 'database'}
        SKIP_PORTS = {27017, 5432, 3306, 6379, 5672, 9092, 2181}

        # First pass — find a service that looks like an API (not a DB)
        for service_name, service in services.items():
            if service_name.lower() in SKIP_NAMES:
                continue
            ports = service.get('ports', [])
            if not ports:
                continue
            port_mapping = str(ports[0])
            external_port = int(port_mapping.split(':')[0].strip('"').strip("'"))
            if external_port in SKIP_PORTS:
                continue
            print(f"🔌 Found API port {external_port} on service '{service_name}'")
            return f"http://localhost:{external_port}"

        # Second pass — just take any port that's not a known DB port
        for service_name, service in services.items():
            ports = service.get('ports', [])
            if not ports:
                continue
            port_mapping = str(ports[0])
            external_port = int(port_mapping.split(':')[0].strip('"').strip("'"))
            if external_port not in SKIP_PORTS:
                print(f"🔌 Found port {external_port} on service '{service_name}'")
                return f"http://localhost:{external_port}"

        return None

    except Exception as e:
        print(f"❌ Error extracting endpoint: {e}")
        return None


def find_docker_file(project_path):
    """Find docker-compose.yaml in project"""
    for root, dirs, files in os.walk(project_path):
        for file in files:
            if file in ['docker-compose.yaml', 'docker-compose.yml']:
                return os.path.join(root, file)
    return None


def start_docker(project_path):
    """Start Docker containers"""
    try:
        docker_file = find_docker_file(project_path)
        if not docker_file:
            return False, "Docker file not found"

        docker_dir = os.path.dirname(docker_file)
        original_dir = os.getcwd()
        os.chdir(docker_dir)

        result = subprocess.run(
            ['docker-compose', 'up', '-d', '--build'],
            capture_output=True,
            text=True,
            timeout=600
        )

        os.chdir(original_dir)

        if result.returncode == 0:
            return True, "Docker started successfully"
        else:
            return False, result.stderr

    except subprocess.TimeoutExpired:
        return False, "Docker startup timeout (>2 minutes)"
    except Exception as e:
        return False, str(e)


def cleanup_docker(project_path):
    """Stop and remove Docker containers"""
    try:
        docker_file = find_docker_file(project_path)
        if docker_file:
            docker_dir = os.path.dirname(docker_file)
            original_dir = os.getcwd()
            os.chdir(docker_dir)
            subprocess.run(['docker-compose', 'down', '-v'],
                           capture_output=True,
                           timeout=30)
            os.chdir(original_dir)
    except Exception:
        pass


if __name__ == '__main__':
    app.run(debug=False, host='0.0.0.0', port=5000)