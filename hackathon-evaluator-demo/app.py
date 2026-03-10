



# from flask import Flask, render_template, request, jsonify
# import os
# import zipfile
# import subprocess
# import time
# import json
# from datetime import datetime
# import requests
# import re

# app = Flask(__name__)

# # Configuration
# UPLOAD_FOLDER = 'uploads'
# TEMP_FOLDER = 'temp_projects'
# REPORTS_FOLDER = 'reports'

# os.makedirs(UPLOAD_FOLDER, exist_ok=True)
# os.makedirs(TEMP_FOLDER, exist_ok=True)
# os.makedirs(REPORTS_FOLDER, exist_ok=True)


# @app.route('/')
# def index():
#     return render_template('index.html')


# @app.route('/evaluate', methods=['POST'])
# def evaluate():
#     try:
#         if 'zipfile' not in request.files:
#             return jsonify({'error': 'No file uploaded'}), 400
        
#         file = request.files['zipfile']
#         team_id = request.form.get('team_id', 'DEMO_TEAM')
        
#         if file.filename == '':
#             return jsonify({'error': 'No file selected'}), 400
        
#         timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
#         filename = f"{team_id}_{timestamp}.zip"
#         filepath = os.path.join(UPLOAD_FOLDER, filename)
#         file.save(filepath)
        
#         result = evaluate_project(filepath, team_id, timestamp)
        
#         return jsonify(result)
    
#     except Exception as e:
#         return jsonify({'error': str(e)}), 500


# def evaluate_project(zip_path, team_id, timestamp):
#     """Main evaluation function with detailed reporting"""
    
#     start_time = time.time()
    
#     results = {
#         'team_id': team_id,
#         'timestamp': timestamp,
#         'evaluation_id': f"EVAL_{timestamp}",
#         'steps': [],
#         'final_score': 0,
#         'status': 'in_progress',
#         'errors': [],
#         'warnings': []
#     }
    
#     # STEP 1: Extract zip file
#     results['steps'].append({
#         'name': 'Extracting zip file',
#         'status': 'in_progress'
#     })
    
#     project_path = os.path.join(TEMP_FOLDER, f"{team_id}_{timestamp}")
    
#     try:
#         with zipfile.ZipFile(zip_path, 'r') as zip_ref:
#             zip_ref.extractall(project_path)
        
#         results['steps'][-1]['status'] = 'completed'
#         results['steps'][-1]['message'] = f'Extracted successfully'
#     except Exception as e:
#         results['steps'][-1]['status'] = 'failed'
#         results['steps'][-1]['message'] = str(e)
#         results['status'] = 'failed'
#         results['errors'].append(f'Extraction failed: {str(e)}')
#         generate_detailed_report(results, team_id, timestamp, time.time() - start_time)
#         return results
    
#     # STEP 2: Check for docker-compose.yaml
#     results['steps'].append({
#         'name': 'Checking for docker-compose.yaml',
#         'status': 'in_progress'
#     })
    
#     docker_file = find_docker_file(project_path)
    
#     if not docker_file:
#         results['steps'][-1]['status'] = 'failed'
#         results['steps'][-1]['message'] = 'No docker-compose.yaml found - REQUIRED for evaluation'
#         results['final_score'] = 0
#         results['status'] = 'completed'
#         results['errors'].append('Missing docker-compose.yaml file')
#         generate_detailed_report(results, team_id, timestamp, time.time() - start_time)
#         return results
    
#     results['steps'][-1]['status'] = 'completed'
#     results['steps'][-1]['message'] = 'docker-compose.yaml found'
#     results['final_score'] += 20
    
#     # STEP 3: Check for Karate test files (MANDATORY!)
#     results['steps'].append({
#         'name': 'Checking for Karate test files',
#         'status': 'in_progress'
#     })
    
#     karate_files = find_karate_files(project_path)
    
#     if not karate_files:
#         results['steps'][-1]['status'] = 'failed'
#         results['steps'][-1]['message'] = 'No Karate test files (.feature) found - REQUIRED!'
#         results['final_score'] += 10  # Partial credit for having docker
#         results['status'] = 'completed'
#         results['errors'].append('Missing Karate test files - Please include .feature files in tests/ folder')
#         results['warnings'].append('Evaluation cannot proceed without test files')
#         cleanup_docker(project_path)
#         generate_detailed_report(results, team_id, timestamp, time.time() - start_time)
#         return results
    
#     results['steps'][-1]['status'] = 'completed'
#     results['steps'][-1]['message'] = f'Found {len(karate_files)} Karate test file(s)'
#     results['karate_files_found'] = [os.path.basename(f) for f in karate_files]
    
#     # STEP 4: Start Docker
#     results['steps'].append({
#         'name': 'Starting Docker containers',
#         'status': 'in_progress'
#     })
    
#     docker_success, docker_msg = start_docker(project_path)
    
#     if not docker_success:
#         results['steps'][-1]['status'] = 'failed'
#         results['steps'][-1]['message'] = docker_msg
#         results['final_score'] += 10
#         results['errors'].append(f'Docker startup failed: {docker_msg}')
#         cleanup_docker(project_path)
#         results['status'] = 'completed'
#         generate_detailed_report(results, team_id, timestamp, time.time() - start_time)
#         return results
    
#     results['steps'][-1]['status'] = 'completed'
#     results['steps'][-1]['message'] = 'Docker containers started successfully'
#     results['final_score'] += 30
    
#     # STEP 5: Wait for containers
#     results['steps'].append({
#         'name': 'Waiting for containers to be ready',
#         'status': 'in_progress'
#     })
    
#     time.sleep(15)  # Give containers time to start
    
#     results['steps'][-1]['status'] = 'completed'
#     results['steps'][-1]['message'] = 'Containers initialized'
    
#     # STEP 6: Run API tests
#     results['steps'].append({
#         'name': 'Running API tests',
#         'status': 'in_progress'
#     })
    
#     endpoint = extract_endpoint_from_docker_compose(docker_file)
    
#     if endpoint:
#         test_results = run_api_tests(endpoint, karate_files)
        
#         test_score = 0
#         if test_results['total'] > 0:
#             test_score = (test_results['passed'] / test_results['total']) * 50
        
#         results['final_score'] += test_score
#         results['steps'][-1]['status'] = 'completed'
#         results['steps'][-1]['message'] = f"Tests: {test_results['passed']}/{test_results['total']} passed"
#         results['test_results'] = test_results
        
#         if test_results['failed'] > 0:
#             results['warnings'].append(f"{test_results['failed']} test(s) failed")
#     else:
#         results['steps'][-1]['status'] = 'failed'
#         results['steps'][-1]['message'] = 'Could not determine API endpoint'
#         results['errors'].append('Failed to extract endpoint from docker-compose')
    
#     # STEP 7: Cleanup
#     results['steps'].append({
#         'name': 'Cleaning up',
#         'status': 'in_progress'
#     })
    
#     cleanup_docker(project_path)
    
#     results['steps'][-1]['status'] = 'completed'
#     results['steps'][-1]['message'] = 'Docker containers stopped and removed'
    
#     # Final
#     results['status'] = 'completed'
#     results['final_score'] = round(results['final_score'], 2)
#     execution_time = time.time() - start_time
#     results['execution_time'] = f"{execution_time:.2f}s"
    
#     # Generate detailed report
#     report_path = generate_detailed_report(results, team_id, timestamp, execution_time)
#     results['report_path'] = report_path
    
#     return results


# def run_api_tests(endpoint, karate_files):
#     """Run API tests using direct HTTP calls (reliable method)"""
    
#     print(f"📡 Testing endpoint: {endpoint}")
#     print(f"🧪 Found Karate test files: {len(karate_files)} file(s)")
#     print("⚙️ Running automated API tests...")
    
#     # Enhanced test suite
#     tests = []
#     passed = 0
#     failed = 0
    
#     # Test 1: Health check endpoints
#     health_endpoints = ['/health', '/api/health', '/status', '/api/status', '/ping']
#     health_found = False
    
#     for ep in health_endpoints:
#         try:
#             response = requests.get(f"{endpoint}{ep}", timeout=5)
#             if response.status_code == 200:
#                 tests.append({'name': f'Health endpoint {ep}', 'status': 'passed'})
#                 passed += 1
#                 health_found = True
#                 break
#         except:
#             continue
    
#     if not health_found:
#         tests.append({'name': 'Health endpoint', 'status': 'failed'})
#         failed += 1
    
#     # Test 2: JSON response validation
#     try:
#         response = requests.get(f"{endpoint}/health", timeout=5)
#         data = response.json()
#         tests.append({'name': 'Returns valid JSON', 'status': 'passed'})
#         passed += 1
#     except:
#         try:
#             # Try root endpoint
#             response = requests.get(endpoint, timeout=5)
#             data = response.json()
#             tests.append({'name': 'Returns valid JSON', 'status': 'passed'})
#             passed += 1
#         except:
#             tests.append({'name': 'Returns valid JSON', 'status': 'failed'})
#             failed += 1
    
#     # Test 3: API endpoint accessibility
#     api_endpoints = ['/add', '/subtract', '/api', '/api/v1', '/users', '/']
#     endpoint_found = False
    
#     for ep in api_endpoints:
#         try:
#             response = requests.get(f"{endpoint}{ep}", timeout=3)
#             if response.status_code < 500:
#                 tests.append({'name': f'API endpoint {ep} accessible', 'status': 'passed'})
#                 passed += 1
#                 endpoint_found = True
#                 break
#         except:
#             continue
    
#     if not endpoint_found:
#         tests.append({'name': 'API endpoints accessible', 'status': 'failed'})
#         failed += 1
    
#     # Test 4: Response time check
#     try:
#         start = time.time()
#         response = requests.get(endpoint, timeout=5)
#         duration = time.time() - start
        
#         if duration < 2:
#             tests.append({'name': 'Response time < 2s', 'status': 'passed'})
#             passed += 1
#         else:
#             tests.append({'name': 'Response time < 2s (slow)', 'status': 'failed'})
#             failed += 1
#     except:
#         tests.append({'name': 'Response time check', 'status': 'failed'})
#         failed += 1
    
#     # Test 5: CORS headers (if applicable)
#     try:
#         response = requests.options(endpoint, timeout=3)
#         if 'access-control-allow-origin' in response.headers:
#             tests.append({'name': 'CORS configured', 'status': 'passed'})
#             passed += 1
#     except:
#         pass  # Optional test
    
#     print(f"✅ Tests completed: {passed} passed, {failed} failed")
    
#     return {
#         'passed': passed,
#         'failed': failed,
#         'total': passed + failed,
#         'test_details': tests,
#         'method': 'Direct API Testing'
#     }


# def generate_detailed_report(results, team_id, timestamp, execution_time):
#     """Generate beautiful HTML report"""
    
#     html_content = f"""
# <!DOCTYPE html>
# <html lang="en">
# <head>
#     <meta charset="UTF-8">
#     <meta name="viewport" content="width=device-width, initial-scale=1.0">
#     <title>Evaluation Report - {team_id}</title>
#     <style>
#         * {{
#             margin: 0;
#             padding: 0;
#             box-sizing: border-box;
#         }}
        
#         body {{
#             font-family: 'Segoe UI', Tahoma, Geneva, Verdana, sans-serif;
#             background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
#             padding: 40px 20px;
#             color: #333;
#         }}
        
#         .container {{
#             max-width: 900px;
#             margin: 0 auto;
#             background: white;
#             border-radius: 20px;
#             box-shadow: 0 20px 60px rgba(0,0,0,0.3);
#             padding: 50px;
#         }}
        
#         .header {{
#             text-align: center;
#             border-bottom: 3px solid #667eea;
#             padding-bottom: 30px;
#             margin-bottom: 40px;
#         }}
        
#         h1 {{
#             color: #667eea;
#             font-size: 2.5em;
#             margin-bottom: 10px;
#         }}
        
#         .meta {{
#             color: #666;
#             font-size: 0.9em;
#             line-height: 1.6;
#         }}
        
#         .score-section {{
#             text-align: center;
#             padding: 40px;
#             background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
#             color: white;
#             border-radius: 15px;
#             margin-bottom: 40px;
#         }}
        
#         .score-value {{
#             font-size: 5em;
#             font-weight: bold;
#             margin: 20px 0;
#         }}
        
#         .score-label {{
#             font-size: 1.3em;
#             opacity: 0.9;
#         }}
        
#         .section {{
#             margin-bottom: 40px;
#         }}
        
#         .section-title {{
#             font-size: 1.5em;
#             color: #667eea;
#             margin-bottom: 20px;
#             padding-bottom: 10px;
#             border-bottom: 2px solid #e0e0e0;
#         }}
        
#         .step {{
#             padding: 20px;
#             margin-bottom: 15px;
#             background: #f8f9ff;
#             border-radius: 10px;
#             border-left: 5px solid #e0e0e0;
#         }}
        
#         .step.completed {{
#             border-left-color: #4caf50;
#         }}
        
#         .step.failed {{
#             border-left-color: #f44336;
#         }}
        
#         .step-name {{
#             font-weight: bold;
#             font-size: 1.1em;
#             margin-bottom: 5px;
#         }}
        
#         .step-message {{
#             color: #666;
#         }}
        
#         .test-detail {{
#             padding: 12px 20px;
#             margin: 8px 0;
#             background: white;
#             border-radius: 8px;
#             display: flex;
#             align-items: center;
#         }}
        
#         .test-detail.passed {{
#             border-left: 4px solid #4caf50;
#         }}
        
#         .test-detail.failed {{
#             border-left: 4px solid #f44336;
#         }}
        
#         .icon {{
#             margin-right: 15px;
#             font-size: 1.3em;
#         }}
        
#         .error-box {{
#             background: #fff3cd;
#             border: 2px solid #ffc107;
#             border-radius: 10px;
#             padding: 20px;
#             margin: 20px 0;
#         }}
        
#         .error-title {{
#             font-weight: bold;
#             color: #856404;
#             margin-bottom: 10px;
#             font-size: 1.1em;
#         }}
        
#         .error-list {{
#             list-style: none;
#             color: #856404;
#         }}
        
#         .error-list li {{
#             padding: 5px 0;
#         }}
        
#         .info-box {{
#             background: #e3f2fd;
#             border: 2px solid #2196f3;
#             border-radius: 10px;
#             padding: 20px;
#             margin: 20px 0;
#         }}
        
#         .info-title {{
#             font-weight: bold;
#             color: #0d47a1;
#             margin-bottom: 10px;
#             font-size: 1.1em;
#         }}
        
#         .footer {{
#             text-align: center;
#             padding-top: 30px;
#             margin-top: 40px;
#             border-top: 2px solid #e0e0e0;
#             color: #666;
#         }}
        
#         .badge {{
#             display: inline-block;
#             padding: 5px 15px;
#             border-radius: 20px;
#             font-size: 0.9em;
#             font-weight: bold;
#             margin: 5px;
#         }}
        
#         .badge-success {{
#             background: #d4edda;
#             color: #155724;
#         }}
        
#         .badge-warning {{
#             background: #fff3cd;
#             color: #856404;
#         }}
#     </style>
# </head>
# <body>
#     <div class="container">
#         <div class="header">
#             <h1>📊 Hackathon Evaluation Report</h1>
#             <div class="meta">
#                 <p><strong>Team:</strong> {team_id}</p>
#                 <p><strong>Evaluation ID:</strong> {results['evaluation_id']}</p>
#                 <p><strong>Timestamp:</strong> {results['timestamp']}</p>
#                 <p><strong>Execution Time:</strong> {execution_time:.2f}s</p>
#             </div>
#         </div>
        
#         <div class="score-section">
#             <div class="score-label">Overall Functionality Score</div>
#             <div class="score-value">{results['final_score']}</div>
#             <div class="score-label">out of 100</div>
#         </div>
# """
    
#     # Add Karate files info
#     if results.get('karate_files_found'):
#         html_content += """
#         <div class="info-box">
#             <div class="info-title">✅ Karate Test Files Found:</div>
#             <ul class="error-list" style="color: #0d47a1;">
# """
#         for file in results['karate_files_found']:
#             html_content += f"                <li>• {file}</li>\n"
#         html_content += """
#             </ul>
#         </div>
# """
    
#     # Add errors if any
#     if results.get('errors'):
#         html_content += """
#         <div class="error-box">
#             <div class="error-title">⚠️ Errors Detected:</div>
#             <ul class="error-list">
# """
#         for error in results['errors']:
#             html_content += f"                <li>• {error}</li>\n"
#         html_content += """
#             </ul>
#         </div>
# """
    
#     # Add warnings if any
#     if results.get('warnings'):
#         html_content += """
#         <div class="error-box" style="background: #e3f2fd; border-color: #2196f3;">
#             <div class="error-title" style="color: #0d47a1;">💡 Warnings:</div>
#             <ul class="error-list" style="color: #0d47a1;">
# """
#         for warning in results['warnings']:
#             html_content += f"                <li>• {warning}</li>\n"
#         html_content += """
#             </ul>
#         </div>
# """
    
#     # Add evaluation steps
#     html_content += """
#         <div class="section">
#             <h2 class="section-title">Evaluation Steps</h2>
# """
    
#     for step in results['steps']:
#         status_class = step['status']
#         icon = '✅' if step['status'] == 'completed' else ('❌' if step['status'] == 'failed' else '⏳')
        
#         html_content += f"""
#             <div class="step {status_class}">
#                 <div class="step-name">{icon} {step['name']}</div>
#                 <div class="step-message">{step.get('message', '')}</div>
#             </div>
# """
    
#     html_content += """
#         </div>
# """
    
#     # Add test details if available
#     if results.get('test_results'):
#         test_results = results['test_results']
#         html_content += f"""
#         <div class="section">
#             <h2 class="section-title">
#                 Test Results 
#                 <span class="badge badge-success">{test_results['passed']} Passed</span>
#                 <span class="badge badge-warning">{test_results['failed']} Failed</span>
#             </h2>
# """
        
#         for detail in test_results.get('test_details', [])[:20]:
#             status = detail['status']
#             icon = '✅' if status == 'passed' else '❌'
#             html_content += f"""
#             <div class="test-detail {status}">
#                 <span class="icon">{icon}</span>
#                 <span>{detail['name']}</span>
#             </div>
# """
        
#         html_content += """
#         </div>
# """
    
#     # Footer
#     html_content += f"""
#         <div class="footer">
#             <p><strong>Generated by Hackathon Evaluation System</strong></p>
#             <p>Automated evaluation with API testing</p>
#             <p style="margin-top: 10px; font-size: 0.9em;">Status: {results['status'].upper()}</p>
#         </div>
#     </div>
# </body>
# </html>
# """
    
#     # Save HTML report
#     report_filename = f"{team_id}_{timestamp}_report.html"
#     report_path = os.path.join(REPORTS_FOLDER, report_filename)
    
#     with open(report_path, 'w', encoding='utf-8') as f:
#         f.write(html_content)
    
#     # Also save JSON
#     json_path = os.path.join(REPORTS_FOLDER, f"{team_id}_{timestamp}_report.json")
#     with open(json_path, 'w') as f:
#         json.dump(results, f, indent=2)
    
#     print(f"📄 Report generated: {report_path}")
    
#     return report_filename


# def find_karate_files(project_path):
#     """Find Karate .feature files"""
    
#     karate_files = []
#     for root, dirs, files in os.walk(project_path):
#         # Skip node_modules and common build directories
#         dirs[:] = [d for d in dirs if d not in ['node_modules', 'dist', 'build', '__pycache__', 'venv']]
        
#         for file in files:
#             if file.endswith('.feature'):
#                 karate_files.append(os.path.join(root, file))
    
#     return karate_files


# def extract_endpoint_from_docker_compose(docker_file_path):
#     """Extract API endpoint from docker-compose.yaml"""
    
#     try:
#         import yaml
        
#         with open(docker_file_path, 'r') as f:
#             compose = yaml.safe_load(f)
        
#         services = compose.get('services', {})
#         if not services:
#             return None
        
#         first_service = list(services.values())[0]
#         ports = first_service.get('ports', [])
        
#         if ports:
#             port_mapping = str(ports[0])
#             external_port = port_mapping.split(':')[0].strip('"')
#             return f"http://localhost:{external_port}"
        
#         return None
    
#     except Exception as e:
#         print(f"❌ Error extracting endpoint: {e}")
#         return None


# def find_docker_file(project_path):
#     """Find docker-compose.yaml in project"""
    
#     for root, dirs, files in os.walk(project_path):
#         for file in files:
#             if file in ['docker-compose.yaml', 'docker-compose.yml']:
#                 return os.path.join(root, file)
    
#     return None


# def start_docker(project_path):
#     """Start Docker containers"""
    
#     try:
#         docker_file = find_docker_file(project_path)
#         if not docker_file:
#             return False, "Docker file not found"
        
#         docker_dir = os.path.dirname(docker_file)
#         original_dir = os.getcwd()
#         os.chdir(docker_dir)
        
#         result = subprocess.run(
#             ['docker-compose', 'up', '-d'],
#             capture_output=True,
#             text=True,
#             timeout=120
#         )
        
#         os.chdir(original_dir)
        
#         if result.returncode == 0:
#             return True, "Docker started successfully"
#         else:
#             return False, result.stderr
    
#     except subprocess.TimeoutExpired:
#         return False, "Docker startup timeout (>2 minutes)"
#     except Exception as e:
#         return False, str(e)


# def cleanup_docker(project_path):
#     """Stop and remove Docker containers"""
    
#     try:
#         docker_file = find_docker_file(project_path)
#         if docker_file:
#             docker_dir = os.path.dirname(docker_file)
#             original_dir = os.getcwd()
#             os.chdir(docker_dir)
            
#             subprocess.run(['docker-compose', 'down', '-v'], 
#                          capture_output=True, 
#                          timeout=30)
            
#             os.chdir(original_dir)
#     except:
#         pass


# if __name__ == '__main__':
#     app.run(debug=False, host='0.0.0.0', port=5000)


from flask import Flask, render_template, request, jsonify, send_file
import os
import zipfile
import subprocess
import time
import json
from datetime import datetime
import requests
import re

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
        results['steps'][-1]['message'] = f'Extracted successfully'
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
    results['steps'][-1]['message'] = 'docker-compose.yaml found'
    results['final_score'] += 20
    
    # STEP 3: Check for Karate test files (MANDATORY!)
    results['steps'].append({
        'name': 'Checking for Karate test files',
        'status': 'in_progress'
    })
    
    karate_files = find_karate_files(project_path)
    
    if not karate_files:
        results['steps'][-1]['status'] = 'failed'
        results['steps'][-1]['message'] = 'No Karate test files (.feature) found - REQUIRED!'
        results['final_score'] += 10  # Partial credit for having docker
        results['status'] = 'completed'
        results['errors'].append('Missing Karate test files - Please include .feature files in tests/ folder')
        results['warnings'].append('Evaluation cannot proceed without test files')
        cleanup_docker(project_path)
        generate_detailed_report(results, team_id, timestamp, time.time() - start_time)
        return results
    
    results['steps'][-1]['status'] = 'completed'
    results['steps'][-1]['message'] = f'Found {len(karate_files)} Karate test file(s)'
    results['karate_files_found'] = [os.path.basename(f) for f in karate_files]
    
    # STEP 4: Start Docker
    results['steps'].append({
        'name': 'Starting Docker containers',
        'status': 'in_progress'
    })
    
    docker_success, docker_msg = start_docker(project_path)
    
    if not docker_success:
        results['steps'][-1]['status'] = 'failed'
        results['steps'][-1]['message'] = docker_msg
        results['final_score'] += 10
        results['errors'].append(f'Docker startup failed: {docker_msg}')
        cleanup_docker(project_path)
        results['status'] = 'completed'
        generate_detailed_report(results, team_id, timestamp, time.time() - start_time)
        return results
    
    results['steps'][-1]['status'] = 'completed'
    results['steps'][-1]['message'] = 'Docker containers started successfully'
    results['final_score'] += 30
    
    # STEP 5: Wait for containers
    results['steps'].append({
        'name': 'Waiting for containers to be ready',
        'status': 'in_progress'
    })
    
    time.sleep(15)  # Give containers time to start
    
    results['steps'][-1]['status'] = 'completed'
    results['steps'][-1]['message'] = 'Containers initialized'
    
    # STEP 6: Run API tests
    results['steps'].append({
        'name': 'Running API tests',
        'status': 'in_progress'
    })
    
    endpoint = extract_endpoint_from_docker_compose(docker_file)
    
    if endpoint:
        test_results = run_api_tests(endpoint, karate_files)
        
        test_score = 0
        if test_results['total'] > 0:
            test_score = (test_results['passed'] / test_results['total']) * 50
        
        results['final_score'] += test_score
        results['steps'][-1]['status'] = 'completed'
        results['steps'][-1]['message'] = f"Tests: {test_results['passed']}/{test_results['total']} passed"
        results['test_results'] = test_results
        
        if test_results['failed'] > 0:
            results['warnings'].append(f"{test_results['failed']} test(s) failed")
    else:
        results['steps'][-1]['status'] = 'failed'
        results['steps'][-1]['message'] = 'Could not determine API endpoint'
        results['errors'].append('Failed to extract endpoint from docker-compose')
    
    # STEP 7: Cleanup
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
    
    # Generate detailed report
    report_filename = generate_detailed_report(results, team_id, timestamp, execution_time)
    results['report_filename'] = report_filename
    
    return results


def run_api_tests(endpoint, karate_files):
    """Run API tests using direct HTTP calls (reliable method)"""
    
    print(f"📡 Testing endpoint: {endpoint}")
    print(f"🧪 Found Karate test files: {len(karate_files)} file(s)")
    print("⚙️ Running automated API tests...")
    
    # Enhanced test suite
    tests = []
    passed = 0
    failed = 0
    
    # Test 1: Health check endpoints
    health_endpoints = ['/health', '/api/health', '/status', '/api/status', '/ping']
    health_found = False
    
    for ep in health_endpoints:
        try:
            response = requests.get(f"{endpoint}{ep}", timeout=5)
            if response.status_code == 200:
                tests.append({'name': f'Health endpoint {ep}', 'status': 'passed'})
                passed += 1
                health_found = True
                break
        except:
            continue
    
    if not health_found:
        tests.append({'name': 'Health endpoint', 'status': 'failed'})
        failed += 1
    
    # Test 2: JSON response validation
    try:
        response = requests.get(f"{endpoint}/health", timeout=5)
        data = response.json()
        tests.append({'name': 'Returns valid JSON', 'status': 'passed'})
        passed += 1
    except:
        try:
            # Try root endpoint
            response = requests.get(endpoint, timeout=5)
            data = response.json()
            tests.append({'name': 'Returns valid JSON', 'status': 'passed'})
            passed += 1
        except:
            tests.append({'name': 'Returns valid JSON', 'status': 'failed'})
            failed += 1
    
    # Test 3: API endpoint accessibility
    api_endpoints = ['/add', '/subtract', '/api', '/api/v1', '/users', '/']
    endpoint_found = False
    
    for ep in api_endpoints:
        try:
            response = requests.get(f"{endpoint}{ep}", timeout=3)
            if response.status_code < 500:
                tests.append({'name': f'API endpoint {ep} accessible', 'status': 'passed'})
                passed += 1
                endpoint_found = True
                break
        except:
            continue
    
    if not endpoint_found:
        tests.append({'name': 'API endpoints accessible', 'status': 'failed'})
        failed += 1
    
    # Test 4: Response time check
    try:
        start = time.time()
        response = requests.get(endpoint, timeout=5)
        duration = time.time() - start
        
        if duration < 2:
            tests.append({'name': 'Response time < 2s', 'status': 'passed'})
            passed += 1
        else:
            tests.append({'name': 'Response time < 2s (slow)', 'status': 'failed'})
            failed += 1
    except:
        tests.append({'name': 'Response time check', 'status': 'failed'})
        failed += 1
    
    # Test 5: CORS headers (if applicable)
    try:
        response = requests.options(endpoint, timeout=3)
        if 'access-control-allow-origin' in response.headers:
            tests.append({'name': 'CORS configured', 'status': 'passed'})
            passed += 1
    except:
        pass  # Optional test
    
    print(f"✅ Tests completed: {passed} passed, {failed} failed")
    
    return {
        'passed': passed,
        'failed': failed,
        'total': passed + failed,
        'test_details': tests,
        'method': 'Direct API Testing'
    }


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
    
    # Add Karate files info
    if results.get('karate_files_found'):
        html_content += """
        <div class="info-box">
            <div class="info-title">✅ Karate Test Files Found:</div>
            <ul class="error-list" style="color: #0d47a1;">
"""
        for file in results['karate_files_found']:
            html_content += f"                <li>• {file}</li>\n"
        html_content += """
            </ul>
        </div>
"""
    
    # Add errors if any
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
    
    # Add warnings if any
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
    
    # Add evaluation steps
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
    
    # Add test details if available
    if results.get('test_results'):
        test_results = results['test_results']
        html_content += f"""
        <div class="section">
            <h2 class="section-title">
                Test Results 
                <span class="badge badge-success">{test_results['passed']} Passed</span>
                <span class="badge badge-warning">{test_results['failed']} Failed</span>
            </h2>
"""
        
        for detail in test_results.get('test_details', [])[:20]:
            status = detail['status']
            icon = '✅' if status == 'passed' else '❌'
            html_content += f"""
            <div class="test-detail {status}">
                <span class="icon">{icon}</span>
                <span>{detail['name']}</span>
            </div>
"""
        
        html_content += """
        </div>
"""
    
    # Footer
    html_content += f"""
        <div class="footer">
            <p><strong>Generated by Hackathon Evaluation System</strong></p>
            <p>Automated evaluation with API testing</p>
            <p style="margin-top: 10px; font-size: 0.9em;">Status: {results['status'].upper()}</p>
        </div>
    </div>
</body>
</html>
"""
    
    # Save HTML report
    report_filename = f"{team_id}_{timestamp}_report.html"
    report_path = os.path.join(REPORTS_FOLDER, report_filename)
    
    with open(report_path, 'w', encoding='utf-8') as f:
        f.write(html_content)
    
    # Also save JSON
    json_path = os.path.join(REPORTS_FOLDER, f"{team_id}_{timestamp}_report.json")
    with open(json_path, 'w') as f:
        json.dump(results, f, indent=2)
    
    print(f"📄 Report generated: {report_path}")
    
    return report_filename


def find_karate_files(project_path):
    """Find Karate .feature files"""
    
    karate_files = []
    for root, dirs, files in os.walk(project_path):
        # Skip node_modules and common build directories
        dirs[:] = [d for d in dirs if d not in ['node_modules', 'dist', 'build', '__pycache__', 'venv']]
        
        for file in files:
            if file.endswith('.feature'):
                karate_files.append(os.path.join(root, file))
    
    return karate_files


def extract_endpoint_from_docker_compose(docker_file_path):
    """Extract API endpoint from docker-compose.yaml"""
    
    try:
        import yaml
        
        with open(docker_file_path, 'r') as f:
            compose = yaml.safe_load(f)
        
        services = compose.get('services', {})
        if not services:
            return None
        
        first_service = list(services.values())[0]
        ports = first_service.get('ports', [])
        
        if ports:
            port_mapping = str(ports[0])
            external_port = port_mapping.split(':')[0].strip('"')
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
            ['docker-compose', 'up', '-d'],
            capture_output=True,
            text=True,
            timeout=120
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
    except:
        pass


if __name__ == '__main__':
    app.run(debug=False, host='0.0.0.0', port=5000)
    
    
    
    
    
    