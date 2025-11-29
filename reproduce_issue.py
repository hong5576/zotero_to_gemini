
import os
import re
from bs4 import BeautifulSoup, Comment

# ================= Copying relevant parts from zotero_to_gemini_v11.py =================

def process_shadow_dom(soup):
    """
    [V11] 无差别拆解所有 Template
    针对 LWW/SingleFile: 只要是 template，不论属性，统统拆开。
    """
    iterations = 0
    while iterations < 15: # 增加迭代次数处理深层嵌套
        has_changes = False
        # 查找文档中所有的 template
        templates = soup.find_all('template', recursive=True)

        for t in templates:
            try:
                # 获取内部 HTML
                content = t.decode_contents()
                # 只要内容不是特别短，就拆包 (避免拆解空 template)
                if content and len(content.strip()) > 10:
                    shadow_soup = BeautifulSoup(content, 'html.parser')
                    t.insert_after(shadow_soup)
                    t.decompose()
                    has_changes = True
            except:
                pass

        if not has_changes: break
        iterations += 1

def clean_html_content(file_path):
    if not file_path: return "", "No File"

    try:
        with open(file_path, 'r', encoding='utf-8', errors='ignore') as f:
            raw_html = f.read()
            soup = BeautifulSoup(raw_html, 'html.parser')

        # 1. 强力拆解 (修复 Raw Dump)
        process_shadow_dom(soup)

        # 2. 移除噪音
        for tag in soup(['script', 'noscript', 'style', 'iframe', 'svg', 'meta', 'link', 'button', 'input', 'form', 'nav', 'footer', 'header']):
            tag.decompose()
        for comment in soup.find_all(string=lambda text: isinstance(text, Comment)):
            comment.extract()
        for img in soup.find_all('img'):
            img.decompose()

        # 3. 智能提取 (V11 增强选择器)
        content = None
        selectors = [
            # LWW / CJASN / JASN (模糊匹配 ID 和 Class)
            {'id': re.compile(r'ArticleBody', re.I)},
            {'class': re.compile(r'ArticleBody', re.I)},
            {'id': 'ejp-article-outline'},
            {'class': 'article-content'},
            {'class': 'article__body'},
            {'class': 'main-article-body'},

            # General / Nature / PMC
            {'class': re.compile(r'c-article-body|main-content', re.I)},
            {'id': re.compile(r'^body$', re.I)},
            {'class': re.compile(r'jig-ncbi-inpagenav', re.I)},
            'article', 'main', {'role': 'main'}
        ]

        # A. 尝试标准选择器
        for sel in selectors:
            if content: break
            try:
                if isinstance(sel, dict):
                    content = soup.find('div', attrs=sel) or soup.find('section', attrs=sel)
                elif isinstance(sel, str):
                    content = soup.find(sel)
            except: continue

            if content and len(content.get_text(strip=True)) < 300:
                content = None

        # B. [V11 新增] 自动寻找最大文本块 (兜底神器)
        # 如果标准选择器没找到，遍历所有 div，找字数最多的那个
        if not content:
            max_len = 0
            best_div = None
            # 只检查第一层级的 div 或 section，避免遍历太深
            candidates = soup.find_all(['div', 'section'])
            for div in candidates:
                # 简单的启发式：必须包含p标签，且不是页脚
                if div.find('p') and not div.get('class', []).__str__().lower().count('footer'):
                    text_len = len(div.get_text(strip=True))
                    if text_len > max_len:
                        max_len = text_len
                        best_div = div

            if best_div and max_len > 1000: # 只有当内容足够长时才采纳
                content = best_div
                # print("  [Info] Auto-detected main content div") # 调试用

        status = ""

        if content:
            status = f"✅ Strict Match"
        else:
            # Fallback to Body
            content = soup.body
            if content:
                # 再次清洗
                noise_patterns = re.compile(r'sidebar|menu|widget|ad-|related|banner|cookie', re.I)
                try:
                    for noise in content.find_all(attrs={'class': noise_patterns}):
                        noise.decompose()
                except: pass

                text_len = len(content.get_text(strip=True))
                if text_len > 800: status = f"⚠️ Body Fallback"
                elif text_len > 0: status = f"⚠️ Weak Content ({text_len} chars)"
                else: status = "❌ Empty"
            else:
                status = "❌ Empty (No Body)"

        # 4. 最终检查
        if not content or status.startswith("❌"):
            try:
                fallback_raw = soup.decode_contents()
                if len(fallback_raw) > 100:
                     return f"<div style='border:2px solid red; padding:10px;'><h3>Extraction Failed</h3><p>Status: {status}</p><hr>{fallback_raw}</div>", "⚠️ Raw Dump"
            except: pass
            return f"<p style='color:red;'>[System Error: Empty. Status: {status}]</p>", status

        # 5. 安全属性清洗
        allowed = ['href', 'id', 'colspan', 'rowspan']
        for tag in content.find_all(True):
            try:
                if tag.attrs:
                    attrs = dict(tag.attrs)
                    for k in attrs:
                        if k not in allowed: del tag.attrs[k]
            except Exception: pass

        return content.decode_contents(), status

    except Exception as e:
        return f"<p>[Error: {e}]</p>", f"❌ Error: {str(e)[:30]}"

# ================= Test Execution =================

test_files = [
    "动静脉瘘患者中细胞因子的系统特征及其与成熟失败的相关性.html",
    "静脉在血液透析动静脉瘘创建手术中获取的组织病理学.html",
    "动静脉瘘和动静脉移植物失败的分子靶点.html",
    "新数据应指导决策：血液透析患者的血管通路.html"
]

for fpath in test_files:
    if os.path.exists(fpath):
        content, status = clean_html_content(fpath)
        print(f"File: {fpath}")
        print(f"Status: {status}")
        print(f"Content Length: {len(content)}")
        print("-" * 20)
    else:
        print(f"File not found: {fpath}")
