from flask import Flask, request, jsonify, send_from_directory
from flask_cors import CORS
from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.chrome.service import Service
from selenium.common.exceptions import TimeoutException, NoSuchElementException, WebDriverException
import time
import random
import os
import shutil
from datetime import datetime
import threading
from urllib.parse import urlparse, parse_qs
from datetime import datetime, timedelta  # NUEVO: Para heartbeat

app = Flask(__name__, static_folder='.')
CORS(app)

test_state = {
    'running': False,
    'progress': 0,
    'total': 0,
    'current': '',
    'logs': [],
    'results': {'success': 0, 'failed': 0, 'valid_credentials': []},
    'last_heartbeat': None  # NUEVO: Detectar cliente desconectado
}

def add_log(message, log_type='info'):
    timestamp = datetime.now().strftime("%H:%M:%S")
    test_state['logs'].append({
        'time': timestamp, 
        'message': message, 
        'type': log_type
    })
    if len(test_state['logs']) > 100:
        test_state['logs'].pop(0)
    print(f"[{timestamp}] [{log_type.upper()}] {message}")

class SeleniumTester:
    def __init__(self, target_url, headless=True):
        self.driver = None
        self.target_url = target_url
        self.headless = headless
        self.initial_url = None
        self.initial_path = None  # NUEVO: Guardar path base
        
    def setup_driver(self):
        """Configura Chrome con opciones mejoradas"""
        add_log("Iniciando navegador Chrome...", "info")
        
        options = Options()
        
        if self.headless:
            options.add_argument('--headless=new')
        
        options.add_argument('--no-sandbox')
        options.add_argument('--disable-dev-shm-usage')
        options.add_argument('--disable-gpu')
        options.add_argument('--disable-software-rasterizer')
        options.add_argument('--window-size=1920,1080')
        options.add_argument('--disable-blink-features=AutomationControlled')
        options.add_argument('--user-agent=Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36')
        options.add_argument('--disable-extensions')
        options.add_argument('--disable-setuid-sandbox')
        options.add_argument('--disable-background-timer-throttling')
        options.add_argument('--disable-backgrounding-occluded-windows')
        options.add_argument('--disable-renderer-backgrounding')
        options.add_argument('--disable-hang-monitor')
        options.add_argument('--disable-ipc-flooding-protection')
        # REMOVIDO: --single-process (causa crashes)
        
        options.add_experimental_option("excludeSwitches", ["enable-automation"])
        options.add_experimental_option('useAutomationExtension', False)
        
        try:
            chromedriver_path = shutil.which('chromedriver') or '/usr/local/bin/chromedriver'
                
            if not os.path.exists(chromedriver_path):
                add_log(f"❌ ChromeDriver no encontrado: {chromedriver_path}", "error")
                return False
            
            add_log(f"ChromeDriver: {chromedriver_path}", "info")
            service = Service(executable_path=chromedriver_path)
            
            self.driver = webdriver.Chrome(service=service, options=options)
            
            self.driver.set_page_load_timeout(90)
            self.driver.set_script_timeout(90)
            self.driver.implicitly_wait(15)
            
            try:
                self.driver.execute_cdp_cmd('Page.addScriptToEvaluateOnNewDocument', {
                    'source': '''
                        Object.defineProperty(navigator, 'webdriver', {get: () => undefined});
                        Object.defineProperty(navigator, 'plugins', {get: () => [1, 2, 3, 4, 5]});
                    '''
                })
            except:
                pass
            
            add_log("✅ Navegador iniciado", "success")
            return True
            
        except WebDriverException as e:
            add_log(f"❌ Error WebDriver: {str(e)[:200]}", "error")
            return False
        except Exception as e:
            add_log(f"❌ Error: {str(e)[:200]}", "error")
            return False
    
    def wait_for_page_load(self, timeout=45):
        """Espera carga completa"""
        try:
            add_log("Esperando carga...", "info")
            
            WebDriverWait(self.driver, timeout).until(
                lambda d: d.execute_script("return document.readyState") == "complete"
            )
            
            WebDriverWait(self.driver, 20).until(
                EC.presence_of_element_located((By.TAG_NAME, "input"))
            )
            
            time.sleep(4)
            add_log("✓ Página cargada", "success")
            return True
            
        except TimeoutException:
            add_log("⚠ Timeout carga", "error")
            return False
    
    def find_login_fields(self):
        """Búsqueda mejorada de campos"""
        add_log("Buscando campos...", "info")
        
        if not self.wait_for_page_load():
            return None, None
        
        username_field = None
        password_field = None
        
        try:
            # PASO 1: Buscar PASSWORD primero
            password_selectors = [
                "input[type='password']",
                "input[name*='password' i]",
                "input[id*='password' i]",
                "input[placeholder*='contraseña' i]",
                "input[placeholder*='password' i]"
            ]
            
            for selector in password_selectors:
                try:
                    elements = self.driver.find_elements(By.CSS_SELECTOR, selector)
                    for elem in elements:
                        if elem.is_displayed() and elem.is_enabled():
                            password_field = elem
                            add_log(f"✓ Password: {selector}", "success")
                            break
                    if password_field:
                        break
                except:
                    continue
            
            if not password_field:
                add_log("❌ No hay campo password", "error")
                return None, None
            
            # PASO 2: Buscar USERNAME/EMAIL
            username_selectors = [
                "input[type='email']",
                "input[type='text']",
                "input[name*='email' i]",
                "input[name*='usuario' i]",
                "input[name*='user' i]",
                "input[id*='email' i]",
                "input[placeholder*='email' i]",
                "input[placeholder*='usuario' i]",
                "input[placeholder*='celular' i]"
            ]
            
            for selector in username_selectors:
                try:
                    elements = self.driver.find_elements(By.CSS_SELECTOR, selector)
                    for elem in elements:
                        if (elem.is_displayed() and 
                            elem.is_enabled() and 
                            elem != password_field):
                            username_field = elem
                            add_log(f"✓ Username: {selector}", "success")
                            break
                    if username_field:
                        break
                except:
                    continue
            
            # FALLBACK: Primer input que no sea password
            if not username_field:
                try:
                    all_inputs = self.driver.find_elements(By.TAG_NAME, "input")
                    for inp in all_inputs:
                        inp_type = (inp.get_attribute("type") or "text").lower()
                        if (inp.is_displayed() and 
                            inp.is_enabled() and 
                            inp_type not in ['password', 'hidden', 'submit', 'button', 'checkbox', 'radio'] and
                            inp != password_field):
                            username_field = inp
                            add_log("✓ Username (fallback)", "success")
                            break
                except:
                    pass
            
            if username_field and password_field:
                add_log("✅ CAMPOS ENCONTRADOS", "success")
                return username_field, password_field
            else:
                add_log("❌ Falta username", "error")
                return None, None
                
        except Exception as e:
            add_log(f"❌ Error: {str(e)[:100]}", "error")
            return None, None
    
    def fill_and_submit(self, username_field, password_field, username, password):
        """Llena y envía credenciales"""
        try:
            add_log(f"Llenando: {username[:15]}...", "info")
            
            # Username
            self.driver.execute_script("arguments[0].scrollIntoView(true);", username_field)
            time.sleep(0.5)
            username_field.click()
            time.sleep(0.3)
            username_field.clear()
            time.sleep(0.5)
            
            for char in username:
                username_field.send_keys(char)
                time.sleep(random.uniform(0.05, 0.12))
            
            time.sleep(0.8)
            
            # Password
            password_field.click()
            time.sleep(0.3)
            password_field.clear()
            time.sleep(0.5)
            
            for char in password:
                password_field.send_keys(char)
                time.sleep(random.uniform(0.05, 0.12))
            
            time.sleep(1)
            
            # Botón submit
            submit_selectors = [
                "//button[contains(translate(., 'ABCDEFGHIJKLMNOPQRSTUVWXYZ', 'abcdefghijklmnopqrstuvwxyz'), 'iniciar')]",
                "//button[contains(translate(., 'ABCDEFGHIJKLMNOPQRSTUVWXYZ', 'abcdefghijklmnopqrstuvwxyz'), 'login')]",
                "//button[contains(translate(., 'ABCDEFGHIJKLMNOPQRSTUVWXYZ', 'abcdefghijklmnopqrstuvwxyz'), 'entrar')]",
                "//button[@type='submit']",
                "//input[@type='submit']",
                "//button[contains(@class,'btn-primary')]",
                "//button[contains(@class,'submit')]",
                "//form//button[1]"
            ]
            
            submitted = False
            for selector in submit_selectors:
                try:
                    button = WebDriverWait(self.driver, 3).until(
                        EC.element_to_be_clickable((By.XPATH, selector))
                    )
                    
                    self.driver.execute_script("arguments[0].scrollIntoView(true);", button)
                    time.sleep(0.3)
                    
                    try:
                        button.click()
                    except:
                        self.driver.execute_script("arguments[0].click();", button)
                    
                    add_log(f"✓ Click", "info")
                    submitted = True
                    break
                except:
                    continue
            
            if not submitted:
                password_field.send_keys("\n")
                add_log("✓ Enter", "info")
            
            return True
            
        except Exception as e:
            add_log(f"❌ Error llenando: {str(e)[:100]}", "error")
            return False
    
    def check_success(self):
        """VERIFICACIÓN CORREGIDA - Mucho más precisa"""
        add_log("Esperando respuesta del servidor...", "info")
        time.sleep(10)  # Espera MÁS larga para páginas lentas
        
        try:
            # VERIFICAR que el navegador sigue vivo
            try:
                _ = self.driver.title  # Test rápido
            except WebDriverException:
                add_log("❌ Navegador cerrado prematuramente", "error")
                return False
            
            current_url = self.driver.current_url
            page_source = self.driver.page_source.lower()
            page_title = self.driver.title.lower()
            
            # Parse URLs
            initial_parsed = urlparse(self.initial_url) if self.initial_url else None
            current_parsed = urlparse(current_url)
            
            add_log(f"URL inicial: {self.initial_url}", "info")
            add_log(f"URL actual: {current_url}", "info")
            
            # === 1. ERRORES EXPLÍCITOS (máxima prioridad) ===
            error_keywords = [
                "email o número de celular válido",
                "contraseña debe tener",
                "credenciales incorrectas",
                "usuario no existe",
                "contraseña incorrecta",
                "invalid credentials",
                "wrong password",
                "incorrect username",
                "incorrect password",
                "authentication failed",
                "login failed",
                "invalid login",
                "invalid email",
                "usuario o contraseña",
                "user or password"
            ]
            
            for keyword in error_keywords:
                if keyword in page_source:
                    add_log(f"❌ ERROR: '{keyword}'", "error")
                    return False
            
            # === 2. ELEMENTOS DE ERROR EN DOM ===
            try:
                error_elements = self.driver.find_elements(By.XPATH, 
                    "//*[contains(@class,'error') or contains(@class,'alert-danger') or " +
                    "contains(@class,'invalid') or contains(@class,'warning')]"
                )
                for elem in error_elements:
                    if elem.is_displayed():
                        error_text = elem.text.strip()
                        if len(error_text) > 5:
                            add_log(f"❌ Error DOM: {error_text[:60]}", "error")
                            return False
            except:
                pass
            
            # === 3. PARÁMETROS DE ERROR EN URL ===
            if current_parsed.query:
                query_params = parse_qs(current_parsed.query)
                error_params = ['error', 'failed', 'invalid', 'incorrect']
                for param in error_params:
                    if param in query_params:
                        add_log(f"❌ Parámetro error en URL: {param}", "error")
                        return False
            
            # === 4. CAMPOS DE LOGIN AÚN PRESENTES (crítico) ===
            try:
                # Buscar CUALQUIER campo password visible
                password_fields = self.driver.find_elements(By.CSS_SELECTOR, "input[type='password']")
                visible_passwords = [pf for pf in password_fields if pf.is_displayed()]
                
                if visible_passwords:
                    # Verificar si es el MISMO formulario de login
                    # (no un formulario de "cambiar contraseña" post-login)
                    login_indicators = self.driver.find_elements(By.XPATH,
                        "//input[contains(@placeholder,'email' or contains(@placeholder,'usuario')]" +
                        "| //button[contains(text(),'Iniciar') or contains(text(),'Login')]"
                    )
                    
                    if any(ind.is_displayed() for ind in login_indicators):
                        add_log("❌ Formulario login aún visible", "error")
                        return False
                        
            except:
                pass
            
            # === 5. VERIFICAR CAMBIO DE URL (mejorado) ===
            url_changed_positively = False
            
            if initial_parsed and current_parsed:
                # Comparar PATH (ignorar query strings y fragmentos)
                initial_path = initial_parsed.path.rstrip('/')
                current_path = current_parsed.path.rstrip('/')
                
                # URL cambió positivamente si:
                # - El PATH es diferente Y
                # - NO contiene "login", "signin", "error", "auth" en el nuevo path
                if current_path != initial_path:
                    forbidden_paths = ['login', 'signin', 'error', 'auth', 'authenticate']
                    if not any(fp in current_path.lower() for fp in forbidden_paths):
                        url_changed_positively = True
                        add_log(f"✓ URL cambió: {initial_path} → {current_path}", "info")
            
            # === 6. INDICADORES DE ÉXITO ===
            success_keywords = [
                "dashboard", "bienvenido", "welcome", "logout", 
                "cerrar sesión", "sign out", "perfil", "profile",
                "configuración", "settings", "account", "cuenta",
                "mi cuenta", "my account", "home", "inicio"
            ]
            
            success_count = sum(1 for kw in success_keywords if kw in page_source)
            
            # También verificar título
            title_success = any(kw in page_title for kw in ['dashboard', 'home', 'inicio', 'perfil'])
            if title_success and 'login' not in page_title:
                success_count += 2
            
            add_log(f"Score éxito: {success_count}, URL cambió: {url_changed_positively}", "info")
            
            # === DECISIÓN FINAL (lógica mejorada) ===
            
            # Caso 1: Evidencia fuerte de éxito
            if success_count >= 3 and url_changed_positively:
                add_log(f"✅ LOGIN EXITOSO (fuerte: score={success_count}, URL+)", "success")
                return True
            
            # Caso 2: Evidencia muy fuerte sin cambio de URL (SPAs)
            if success_count >= 5:
                add_log(f"✅ LOGIN EXITOSO (SPA: score={success_count})", "success")
                return True
            
            # Caso 3: URL cambió pero score moderado
            if url_changed_positively and success_count >= 2:
                add_log(f"✅ LOGIN EXITOSO (score={success_count}, URL+)", "success")
                return True
            
            # Caso 4: No hay evidencia suficiente
            add_log(f"❌ Login fallido (score={success_count}, URL={url_changed_positively})", "error")
            return False
            
        except WebDriverException as e:
            add_log(f"❌ Error WebDriver en verificación: {str(e)[:100]}", "error")
            return False
        except Exception as e:
            add_log(f"❌ Error verificando: {str(e)[:150]}", "error")
            return False
    
    def test_credential(self, username, password):
        """Prueba una credencial con reintentos"""
        max_retries = 2
        
        for attempt in range(max_retries):
            try:
                if attempt > 0:
                    add_log(f"Reintento {attempt + 1}/{max_retries}", "info")
                    time.sleep(3)
                
                add_log(f"→ Probando: {username}", "info")
                
                # Navegar y ESPERAR a que cargue completamente
                self.driver.get(self.target_url)
                time.sleep(5)  # Espera inicial MÁS larga
                
                # GUARDAR URL DESPUÉS de posibles redirects
                self.initial_url = self.driver.current_url
                self.initial_path = urlparse(self.initial_url).path
                
                add_log(f"URL base guardada: {self.initial_url}", "info")
                
                user_field, pass_field = self.find_login_fields()
                if not user_field or not pass_field:
                    add_log("⚠ Campos no encontrados", "error")
                    if attempt < max_retries - 1:
                        continue  # Reintentar
                    return False
                
                if not self.fill_and_submit(user_field, pass_field, username, password):
                    if attempt < max_retries - 1:
                        continue  # Reintentar
                    return False
                
                result = self.check_success()
                
                if result:
                    add_log(f"🎯 VÁLIDA: {username}:{password}", "success")
                
                return result
                
            except WebDriverException as e:
                add_log(f"❌ Error WebDriver: {str(e)[:100]}", "error")
                if attempt < max_retries - 1:
                    add_log("Reintentando...", "info")
                    time.sleep(5)
                    continue
                return False
            except Exception as e:
                add_log(f"❌ Error: {str(e)[:150]}", "error")
                if attempt < max_retries - 1:
                    continue
                return False
        
        return False  # Si todos los reintentos fallan
    
    def cleanup(self):
        """Cierra navegador"""
        if self.driver:
            try:
                self.driver.quit()
                add_log("Navegador cerrado", "info")
            except:
                pass

def run_test_thread(target_url, credentials):
    """Thread de testing con detección de cliente desconectado"""
    test_state['running'] = True
    test_state['progress'] = 0
    test_state['total'] = len(credentials)
    test_state['logs'] = []
    test_state['results'] = {'success': 0, 'failed': 0, 'valid_credentials': []}
    test_state['last_heartbeat'] = datetime.now()  # NUEVO
    
    tester = SeleniumTester(target_url, headless=True)
    
    if not tester.setup_driver():
        test_state['running'] = False
        add_log("❌ No se pudo iniciar navegador", "error")
        return
    
    try:
        for i, (username, password) in enumerate(credentials):
            # NUEVO: Verificar si el cliente sigue conectado
            if test_state['last_heartbeat']:
                time_since_heartbeat = datetime.now() - test_state['last_heartbeat']
                if time_since_heartbeat > timedelta(seconds=30):
                    add_log("⚠ Cliente desconectado - deteniendo test", "info")
                    test_state['running'] = False
                    break
            
            if not test_state['running']:
                add_log("⚠ Test detenido", "info")
                break
            
            test_state['current'] = f"{username}:****"
            test_state['progress'] = i + 1
            
            if tester.test_credential(username, password):
                test_state['results']['success'] += 1
                test_state['results']['valid_credentials'].append({
                    'username': username,
                    'password': password
                })
                time.sleep(10)  # Pausa larga tras éxito
            else:
                test_state['results']['failed'] += 1
                time.sleep(random.uniform(4, 6))
            
    except Exception as e:
        add_log(f"❌ Error fatal: {str(e)[:200]}", "error")
    finally:
        tester.cleanup()
        test_state['running'] = False
        test_state['last_heartbeat'] = None
        add_log("✓ Test finalizado", "info")

@app.route('/')
def index():
    return send_from_directory('.', 'index.html')

@app.route('/api/start', methods=['POST'])
def start_test():
    if test_state['running']:
        return jsonify({'error': 'Test ya corriendo'}), 400
    
    data = request.json
    target_url = data.get('target_url')
    credentials_text = data.get('credentials', '')
    
    if not target_url:
        return jsonify({'error': 'URL requerida'}), 400
    
    credentials = []
    for line in credentials_text.strip().split('\n'):
        line = line.strip()
        if line and ':' in line and not line.startswith('#'):
            parts = line.split(':', 1)
            if len(parts) == 2:
                username = parts[0].strip()
                password = parts[1].strip()
                if username and password:
                    credentials.append((username, password))
    
    if not credentials:
        return jsonify({'error': 'No hay credenciales válidas'}), 400
    
    thread = threading.Thread(target=run_test_thread, args=(target_url, credentials))
    thread.daemon = False  # NO daemon - evita cierre prematuro
    thread.start()
    
    return jsonify({'message': 'Test iniciado', 'total': len(credentials)})

@app.route('/api/stop', methods=['POST'])
def stop_test():
    test_state['running'] = False
    return jsonify({'message': 'Test detenido'})

@app.route('/api/status', methods=['GET'])
def get_status():
    # NUEVO: Actualizar heartbeat cuando el cliente pide status
    if test_state['running']:
        test_state['last_heartbeat'] = datetime.now()
    return jsonify(test_state)

@app.route('/api/heartbeat', methods=['POST'])
def heartbeat():
    """Endpoint para que el cliente informe que sigue conectado"""
    if test_state['running']:
        test_state['last_heartbeat'] = datetime.now()
        return jsonify({'status': 'ok', 'running': True})
    return jsonify({'status': 'ok', 'running': False})

@app.route('/api/clear', methods=['POST'])
def clear_logs():
    test_state['logs'] = []
    test_state['results'] = {'success': 0, 'failed': 0, 'valid_credentials': []}
    return jsonify({'message': 'Logs limpiados'})

if __name__ == '__main__':
    port = int(os.environ.get('PORT', 8080))
    app.run(host='0.0.0.0', port=port, debug=False)