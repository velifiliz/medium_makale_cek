import os
import re
import ssl
import json
import urllib.request
import urllib.error
import xml.etree.ElementTree as ET
from pathlib import Path
import tkinter as tk
from tkinter import messagebox, ttk
from tkinter.scrolledtext import ScrolledText
import threading

ROOT = Path(__file__).resolve().parent
MAKALELER_DIR = ROOT / "articles"
MAKALELER_DIR.mkdir(parents=True, exist_ok=True)
log_lock = threading.Lock()

def clean_html(raw_html):
    cleanr = re.compile('<.*?>')
    cleantext = re.sub(cleanr, '', raw_html)
    cleantext = cleantext.replace('&nbsp;', ' ').replace('&amp;', '&').replace('&lt;', '<').replace('&gt;', '>')
    return re.sub(r'\n\s*\n', '\n\n', cleantext).strip()

def slugify(text: str) -> str:
    tr_map = {
        'ç': 'c', 'Ç': 'c',
        'ğ': 'g', 'Ğ': 'g',
        'ı': 'i', 'İ': 'i',
        'ö': 'o', 'Ö': 'o',
        'ş': 's', 'Ş': 's',
        'ü': 'u', 'Ü': 'u',
        'Â': 'a', 'â': 'a',
        'Î': 'i', 'î': 'i',
        'Û': 'u', 'û': 'u'
    }
    for tr_char, eng_char in tr_map.items():
        text = text.replace(tr_char, eng_char)
        
    text = text.lower()
    text = re.sub(r'[\s_]+', '_', text)
    text = re.sub(r'[^a-z0-9_]', '', text)
    text = text.strip('_')
    return text

def extract_username(url_or_username):
    if "medium.com/" in url_or_username:
        match = re.search(r'@([^/?]+)', url_or_username)
        if match:
            return f"@{match.group(1)}"
    return url_or_username if url_or_username.startswith("@") else f"@{url_or_username}"

def is_article_url(url: str) -> bool:
    if not (url.startswith("http://") or url.startswith("https://")):
        return False
        
    from urllib.parse import urlparse
    parsed = urlparse(url)
    netloc = parsed.netloc.lower()
    path = parsed.path.strip("/")
    
    if "medium.com" not in netloc:
        return False
        
    if not path:
        return False
        
    parts = path.split("/")
    
    # Profil şablonları:
    # 1. medium.com/@username veya medium.com/u/id
    if netloc in ["medium.com", "www.medium.com"]:
        if len(parts) == 1 and parts[0].startswith("@"):
            return False
        if len(parts) == 2 and parts[0] == "u":
            return False
            
    # 2. username.medium.com alt sayfaları (about, lists vb.)
    if len(parts) == 1 and parts[0] in ["about", "lists", "foliage", "sitemap"]:
        return False
        
    return True

def resolve_dns_google(hostname: str) -> str:
    url = f"https://dns.google/resolve?name={hostname}&type=A"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        context = ssl._create_unverified_context()
        with urllib.request.urlopen(req, context=context, timeout=10) as response:
            data = json.loads(response.read().decode())
            if "Answer" in data and len(data["Answer"]) > 0:
                return data["Answer"][0]["data"]
    except Exception:
        pass
    return None

def fetch_single_article(url, log_widget=None):
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,image/apng,*/*;q=0.8,application/signed-exchange;v=b3;q=0.7",
        "Accept-Language": "tr-TR,tr;q=0.9,en-US;q=0.8,en;q=0.7"
    }
    context = ssl._create_unverified_context()
    html_bytes = None
    last_error = ""

    # 1. DNS engellerini aşmak için IP tabanlı Freedium denemesi
    freedium_ip = resolve_dns_google("freedium.to")
    if freedium_ip:
        if url.startswith("http"):
            freedium_url = f"https://{freedium_ip}/{url}"
        else:
            freedium_url = f"https://{freedium_ip}/https://{url}"
        headers["Host"] = "freedium.to"
        if log_widget:
            log_message(log_widget, f"Freedium (IP tabanlı) deneniyor: {freedium_url}")
        try:
            req = urllib.request.Request(freedium_url, headers=headers)
            with urllib.request.urlopen(req, context=context, timeout=20) as response:
                html_bytes = response.read()
            if log_widget:
                log_message(log_widget, "[Başarılı] IP tabanlı Freedium üzerinden içerik çekildi.")
        except Exception as e:
            last_error = f"Freedium IP Hatası: {e}"
            if log_widget:
                log_message(log_widget, f"[Başarısız] {last_error}")
            if "Host" in headers:
                del headers["Host"]

    # 2. Standart Freedium Alan Adı denemesi
    if not html_bytes:
        if url.startswith("http"):
            freedium_url = f"https://freedium.to/{url}"
        else:
            freedium_url = f"https://freedium.to/https://{url}"
        if log_widget:
            log_message(log_widget, f"Freedium (Alan adı) deneniyor: {freedium_url}")
        try:
            req = urllib.request.Request(freedium_url, headers=headers)
            with urllib.request.urlopen(req, context=context, timeout=20) as response:
                html_bytes = response.read()
            if log_widget:
                log_message(log_widget, "[Başarılı] Freedium alan adı üzerinden içerik çekildi.")
        except Exception as e:
            last_error = f"Freedium Alan Adı Hatası: {e}"
            if log_widget:
                log_message(log_widget, f"[Başarısız] {last_error}")

    # 3. ReadMedium Proxy denemesi
    if not html_bytes:
        # URL zaten http/https içeriyorsa doğrudan kullan
        if url.startswith("http"):
            readmedium_url = f"https://readmedium.com/{url}"
        else:
            readmedium_url = f"https://readmedium.com/https://{url}"
        if log_widget:
            log_message(log_widget, f"ReadMedium deneniyor: {readmedium_url}")
        try:
            req = urllib.request.Request(readmedium_url, headers=headers)
            with urllib.request.urlopen(req, context=context, timeout=20) as response:
                html_bytes = response.read()
            if log_widget:
                log_message(log_widget, "[Başarılı] ReadMedium üzerinden içerik çekildi.")
        except Exception as e:
            last_error = f"ReadMedium Hatası: {e}"
            if log_widget:
                log_message(log_widget, f"[Başarısız] {last_error}")

    if not html_bytes:
        raise Exception(f"Makale indirilemedi. Son hata: {last_error}")

    html_text = html_bytes.decode('utf-8', errors='ignore')
    
    # Başlığı önce <h1> etiketinden al, yoksa <title> etiketine bak
    # ReadMedium'un kendi başlıklarını atla
    title = None
    h1_matches = re.findall(r'<h1.*?>(.*?)</h1>', html_text, re.IGNORECASE | re.DOTALL)
    for h1 in h1_matches:
        clean_h1 = clean_html(h1)
        if clean_h1 and "read medium" not in clean_h1.lower() and "articles with ai" not in clean_h1.lower():
            title = clean_h1
            break
    
    if not title:
        title_match = re.search(r'<title>(.*?)</title>', html_text, re.IGNORECASE)
        if title_match:
            title = title_match.group(1)
            title = re.split(r' \| by | - | \| ', title)[0].strip()
            if "read medium" in title.lower() or "articles with ai" in title.lower():
                title = None
        if not title:
            title = "Başlıksız Makale"
        
    article_html = ""
    # ReadMedium ve Freedium için daha iyi parsing - class veya id bazlı arama
    # Önce article/main etiketlerini dene
    for tag in ["article", "main"]:
        article_match = re.search(f'<{tag}.*?>(.*?)</{tag}>', html_text, re.DOTALL | re.IGNORECASE)
        if article_match and ("<p" in article_match.group(1)):
            article_html = article_match.group(1)
            break
    
    # Bulunamazsa, ReadMedium'un tipik yapılarını dene (div.post-content, div.article vs.)
    if not article_html:
        for pattern in [
            r'<div[^>]*class=["\'][^"\']*(?:post|article|content|story)[^"\']*["\'][^>]*>(.*?)</div>',
            r'<div[^>]*id=["\'][^"\']*(?:post|article|content)[^"\']*["\'][^>]*>(.*?)</div>'
        ]:
            matches = re.findall(pattern, html_text, re.DOTALL | re.IGNORECASE)
            for match in matches:
                if "<p" in match and len(match) > 200:
                    article_html = match
                    break
            if article_html:
                break
    
    # Hala bulunamazsa genel div arama
    if not article_html:
        for tag in ["div"]:
            article_match = re.search(f'<{tag}.*?>(.*?)</{tag}>', html_text, re.DOTALL | re.IGNORECASE)
            if article_match and ("<p" in article_match.group(1)) and len(article_match.group(1)) > 300:
                article_html = article_match.group(1)
                break
            
    if not article_html:
        article_html = html_text
        
    elements = re.findall(r'<(p|h1|h2|h3|h4).*?>(.*?)</\1>', article_html, re.DOTALL | re.IGNORECASE)
    
    content_lines = []
    for tag, content in elements:
        clean_content = clean_html(content)
        # Reklam veya arayüz linklerini süz (ReadMedium'un kendi metinleri dahil)
        skip_keywords = ["OpenAI", "o1 chat", "o1 API", "Terms of Service", "Privacy Policy", 
                         "Read Medium articles with AI", "read medium", "articles with ai", 
                         "sign up", "log in", "subscribe", "become a member"]
        if clean_content and not any(x.lower() in clean_content.lower() for x in skip_keywords):
            if tag.startswith('h'):
                content_lines.append(f"\n{clean_content}\n")
            else:
                content_lines.append(clean_content)
                
    article_content = "\n\n".join(content_lines).strip()
    
    return {
        "title": title,
        "content": article_content
    }


def log_message(text_widget, message: str):
    with log_lock:
        timestamp = datetime_now_str()
        formatted_message = f"[{timestamp}] {message}\n"
        text_widget.insert(tk.END, formatted_message)
        text_widget.see(tk.END)

def datetime_now_str():
    from datetime import datetime
    return datetime.now().strftime("%H:%M:%S")

class MediumScraperApp:
    def __init__(self, root):
        self.root = root
        self.root.title("Medium Makale Çekici")
        self.root.geometry("600x550")
        
        self.root.rowconfigure(3, weight=1)
        self.root.columnconfigure(0, weight=1)
        
        # 1. URL Giriş Alanı
        self.input_frame = tk.LabelFrame(root, text="Medium Profil Bilgisi veya Makale URL'si", padx=10, pady=10)
        self.input_frame.grid(row=0, column=0, padx=15, pady=5, sticky="ew")
        
        self.url_label = tk.Label(self.input_frame, text="Medium URL, Kullanıcı Adı veya Doğrudan Makale Linki:")
        self.url_label.pack(anchor="w")
        
        self.url_var = tk.StringVar(value="https://medium.com/@welifiliz")
        self.url_entry = tk.Entry(self.input_frame, textvariable=self.url_var, width=50)
        self.url_entry.pack(fill=tk.X, expand=True, pady=5, ipady=3)
        
        self.fetch_button = tk.Button(
            self.input_frame, 
            text="Makaleleri Çek ve Seçilen Kategoriye Kaydet", 
            command=self.start_fetch, 
            bg="#3498db", 
            fg="white", 
            font=("Arial", 9, "bold"),
            pady=5
        )
        self.fetch_button.pack(fill=tk.X, pady=(5, 0))
        
        # 2. Kategori Seçim Alanı (Combobox / Select)
        self.category_frame = tk.LabelFrame(root, text="İndirilecek Kategori (articles/ Altındaki Klasörler)", padx=10, pady=10)
        self.category_frame.grid(row=1, column=0, padx=15, pady=5, sticky="ew")
        
        self.category_combo = ttk.Combobox(self.category_frame, state="readonly", width=50)
        self.category_combo.pack(side="left", fill="x", expand=True, padx=(0, 10))
        
        self.refresh_btn = tk.Button(
            self.category_frame,
            text="Yenile",
            command=self.load_local_categories,
            font=("Arial", 9)
        )
        self.refresh_btn.pack(side="right")
        
        # 3. İlerleme Durumu
        self.progress_frame = tk.Frame(root)
        self.progress_frame.grid(row=2, column=0, padx=15, pady=5, sticky="ew")
        
        self.progress_bar = ttk.Progressbar(self.progress_frame, orient="horizontal", mode="determinate")
        self.progress_bar.pack(fill=tk.X, expand=True)
        
        # 4. Log Ekranı
        self.log_frame = tk.LabelFrame(root, text="İşlem Günlüğü", padx=10, pady=10)
        self.log_frame.grid(row=3, column=0, padx=15, pady=10, sticky="nsew")
        
        self.log_area = ScrolledText(self.log_frame, wrap=tk.WORD, height=12)
        self.log_area.pack(fill=tk.BOTH, expand=True)
        
        log_message(self.log_area, "Arayüz hazır. Lütfen indirmek istediğiniz kategoriyi seçip butona basın.")
        
        # articles altındaki klasörleri yükle
        self.load_local_categories()

    def load_local_categories(self):
        local_categories = []
        if MAKALELER_DIR.exists():
            for p in MAKALELER_DIR.iterdir():
                if p.is_dir():
                    local_categories.append(p.name)
        
        if not local_categories:
            self.category_combo.config(values=[])
            self.category_combo.set("Lütfen articles/ altında bir klasör oluşturun.")
            self.fetch_button.config(state=tk.DISABLED)
            return
            
        sorted_categories = sorted(local_categories)
        self.category_combo.config(values=sorted_categories)
        self.category_combo.set("") # Seçili olarak gelmesin
        self.fetch_button.config(state=tk.NORMAL)

    def update_progress(self, val):
        self.root.after(0, lambda: self.progress_bar.configure(value=val))

    def start_fetch(self):
        url_input = self.url_var.get().strip()
        if not url_input:
            messagebox.showwarning("Uyarı", "Lütfen geçerli bir Medium adresi veya kullanıcı adı girin.")
            return
            
        selected_folder = self.category_combo.get().strip()
        if not selected_folder or selected_folder.startswith("Lütfen"):
            messagebox.showwarning("Uyarı", "Lütfen makalelerin indirileceği bir kategori seçin.")
            return
            
        self.fetch_button.config(state=tk.DISABLED)
        self.url_entry.config(state=tk.DISABLED)
        self.update_progress(0)
        
        threading.Thread(target=self.fetch_process, args=(url_input, selected_folder), daemon=True).start()

    def fetch_process(self, target_input, selected_folder):
        is_single = is_article_url(target_input)
        
        if is_single:
            log_message(self.log_area, f"Tekil makale indiriliyor: {target_input}")
            self.update_progress(30)
            try:
                art = fetch_single_article(target_input, self.log_area)
                articles = [art]
                self.update_progress(70)
            except Exception as e:
                log_message(self.log_area, f"Hata: Makale indirilemedi: {e}")
                self.end_process()
                return
        else:
            username = extract_username(target_input)
            rss_url = f"https://medium.com/feed/{username}"
            
            log_message(self.log_area, f"RSS beslemesi çekiliyor: {rss_url}")
            self.update_progress(20)
            
            headers = {
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36"
            }
            
            req = urllib.request.Request(rss_url, headers=headers)
            context = ssl._create_unverified_context()
            
            try:
                with urllib.request.urlopen(req, context=context, timeout=20) as response:
                    xml_data = response.read()
                self.update_progress(50)
            except urllib.error.HTTPError as e:
                log_message(self.log_area, f"Hata: Medium RSS beslemesi alınamadı. HTTP Kodu: {e.code}")
                self.end_process()
                return
            except Exception as e:
                log_message(self.log_area, f"Hata: Bağlantı kurulurken beklenmedik hata oluştu: {e}")
                self.end_process()
                return
                
            articles = []
            try:
                root = ET.fromstring(xml_data)
                for item in root.findall('.//item'):
                    title_node = item.find('title')
                    
                    content = ""
                    content_encoded = item.find('{http://purl.org/rss/1.0/modules/content/}encoded')
                    if content_encoded is not None:
                        content = content_encoded.text
                    else:
                        desc_node = item.find('description')
                        if desc_node is not None:
                            content = desc_node.text
                    
                    title = title_node.text if title_node is not None else "Başlıksız Makale"
                    
                    articles.append({
                        "title": title,
                        "content": clean_html(content) if content else ""
                    })
                
                self.update_progress(70)
            except ET.ParseError as e:
                log_message(self.log_area, f"Hata: XML veri yapısı ayrıştırılamadı: {e}")
                self.end_process()
                return
                
        if not articles:
            log_message(self.log_area, "Herhangi bir makale bulunamadı veya boş döndü.")
            self.end_process()
            return
            
        log_message(self.log_area, f"Toplam {len(articles)} makale bulundu. {selected_folder} klasörüne kaydediliyor...")
        
        saved_count = 0
        total_articles = len(articles)
        
        # Klasör yolunu oluştur
        cat_dir = MAKALELER_DIR / selected_folder
        cat_dir.mkdir(parents=True, exist_ok=True)
        
        for idx, art in enumerate(articles):
            title = art["title"]
            safe_title = slugify(title)
            if not safe_title:
                safe_title = "makale"
            safe_title = safe_title[:80]
            
            article_text = f"{art['title']}\n\n{art['content']}"
            file_path = cat_dir / f"{safe_title}.txt"
            
            try:
                with open(file_path, "w", encoding="utf-8") as f:
                    f.write(article_text)
                log_message(self.log_area, f"Kaydedildi: {file_path.name}")
                saved_count += 1
            except Exception as e:
                log_message(self.log_area, f"Hata: {title} yazılırken hata oluştu: {e}")
            
            progress_val = 70 + int((idx + 1) / total_articles * 30)
            self.update_progress(progress_val)
            
        self.update_progress(100)
        log_message(self.log_area, f"İşlem tamamlandı! Toplam {saved_count} dosya '{selected_folder}' klasörüne kaydedildi.")
        self.end_process()

    def end_process(self):
        self.root.after(0, self._enable_inputs)

    def _enable_inputs(self):
        self.fetch_button.config(state=tk.NORMAL)
        self.url_entry.config(state=tk.NORMAL)

def main():
    root = tk.Tk()
    app = MediumScraperApp(root)
    root.mainloop()

if __name__ == "__main__":
    main()
