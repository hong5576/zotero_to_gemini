import sqlite3
import os
import re
import html
import pathlib
from bs4 import BeautifulSoup, Comment

# ================= 配置区域 =================
DB_PATH = r"G:\minis\zotero_local\zotero.sqlite"
STORAGE_PATH = r"G:\minis\zotero_local\storage"
TARGET_COLLECTION_PATH = ["2 组外论文", "2 血透 AVF材料 增材"]
OUTPUT_FILE = "v11_Zotero_Knowledge_Base_Merged.html"

# ================= 1. 数据库操作 =================

def get_db_connection():
    if not os.path.exists(DB_PATH):
        raise FileNotFoundError(f"找不到数据库: {DB_PATH}")
    try:
        db_path_obj = pathlib.Path(DB_PATH).absolute()
        db_uri = f"{db_path_obj.as_uri()}?mode=ro" 
        return sqlite3.connect(db_uri, uri=True)
    except:
        return sqlite3.connect(DB_PATH)

def find_target_collection_id(cursor, path_list):
    parent_id = None 
    library_id = 1 
    for folder_name in path_list:
        query_base = "SELECT collectionID FROM collections WHERE collectionName = ? AND libraryID = ?"
        if parent_id is None:
            query = query_base + " AND parentCollectionID IS NULL"
            cursor.execute(query, (folder_name, library_id))
        else:
            query = query_base + " AND parentCollectionID = ?"
            cursor.execute(query, (folder_name, library_id, parent_id))
        result = cursor.fetchone()
        if result: parent_id = result[0]
        else: return None
    return parent_id

def get_all_recursive_collection_ids(cursor, parent_col_id):
    ids = [parent_col_id]
    cursor.execute("SELECT collectionID FROM collections WHERE parentCollectionID = ?", (parent_col_id,))
    children = cursor.fetchall()
    for child in children:
        ids.extend(get_all_recursive_collection_ids(cursor, child[0]))
    return ids

def get_items_in_collections(cursor, collection_ids):
    ids_str = ','.join('?' * len(collection_ids))
    try:
        cursor.execute("SELECT 1 FROM deletedItems LIMIT 1")
        has_deleted_table = True
    except:
        has_deleted_table = False
    trash_filter = "AND I.itemID NOT IN (SELECT itemID FROM deletedItems)" if has_deleted_table else ""
    query = f"""
        SELECT DISTINCT CI.itemID 
        FROM collectionItems CI
        JOIN items I ON CI.itemID = I.itemID
        WHERE CI.collectionID IN ({ids_str}) 
        AND I.itemTypeID NOT IN (1, 2)
        AND I.itemID NOT IN (SELECT itemID FROM itemAttachments)
        {trash_filter}
    """
    cursor.execute(query, collection_ids)
    return [row[0] for row in cursor.fetchall()]

def get_item_metadata(cursor, item_id):
    cursor.execute("SELECT key FROM items WHERE itemID = ?", (item_id,))
    res = cursor.fetchone()
    if not res: return None
    key = res[0]
    query = """
        SELECT F.fieldName, V.value FROM itemData ID
        JOIN itemDataValues V ON ID.valueID = V.valueID
        JOIN fields F ON ID.fieldID = F.fieldID WHERE ID.itemID = ?
    """
    cursor.execute(query, (item_id,))
    data = {row[0]: row[1] for row in cursor.fetchall()}
    date_str = data.get("date", "")
    year = date_str[:4] if len(date_str) >= 4 else ""
    
    return {
        "itemID": item_id,
        "Parent Key": key,
        "Rights": data.get("rights", ""),
        "Year": year,
        "Title": data.get("title", "Untitled"),
        "Journal Abbr": data.get("journalAbbreviation", data.get("publicationTitle", "")),
        "has_html": False, 
        "extract_status": "No HTML",
        "attachments": [] 
    }

def find_all_html_attachments(cursor, parent_item_id):
    query = """
        SELECT I.key, IA.path FROM itemAttachments IA
        JOIN items I ON IA.itemID = I.itemID
        WHERE IA.parentItemID = ?
        AND (IA.path LIKE '%html%' OR IA.contentType = 'text/html' OR IA.path LIKE 'storage:%')
    """
    cursor.execute(query, (parent_item_id,))
    attachments = cursor.fetchall()
    valid_attachments = []
    for att_key, att_path in attachments:
        storage_dir = os.path.join(STORAGE_PATH, att_key)
        if os.path.exists(storage_dir):
            try:
                files = os.listdir(storage_dir)
                for f in files:
                    if f.lower().endswith(('.html', '.htm')):
                        full_path = os.path.join(storage_dir, f)
                        size = os.path.getsize(full_path)
                        if size > 2048: 
                            valid_attachments.append({
                                'key': att_key,
                                'path': full_path, 
                                'filename': f, 
                                'size': size,
                                'status': 'Pending'
                            })
            except: pass
    valid_attachments.sort(key=lambda x: x['size'], reverse=True)
    return valid_attachments

# ================= 2. HTML 清洗 (V11 核弹级拆解版) =================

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

# ================= 3. 主程序 =================

def main():
    print("=== Zotero 知识库导出工具 V11 (Raw Dump/LWW 终极修复) ===")
    
    conn = get_db_connection()
    cursor = conn.cursor()
    
    print(f"定位目标分类: {' > '.join(TARGET_COLLECTION_PATH)}")
    target_col_id = find_target_collection_id(cursor, TARGET_COLLECTION_PATH)
    if not target_col_id: return

    print("正在查找子文件夹...")
    all_col_ids = get_all_recursive_collection_ids(cursor, target_col_id)
    print(f"  [√] 范围: {len(all_col_ids)} 个文件夹")

    print("正在扫描文献...")
    item_ids = get_items_in_collections(cursor, all_col_ids)
    print(f"  [√] 发现: {len(item_ids)} 条有效文献")
    
    kb_data = []
    
    print("正在预处理所有附件状态...")
    for i_id in item_ids:
        meta = get_item_metadata(cursor, i_id)
        if meta:
            attachments = find_all_html_attachments(cursor, i_id)
            if attachments:
                meta['has_html'] = True
                for att in attachments:
                    _, st = clean_html_content(att['path'])
                    att['status'] = st
                meta['attachments'] = attachments
                print(f"    [+] {meta['Title'][:20]}... -> {attachments[0]['status']}")
            else:
                meta['has_html'] = False
            
            kb_data.append(meta)
            
    # 生成文件
    with open(OUTPUT_FILE, 'w', encoding='utf-8') as f:
        f.write("""<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
<title>Zotero Merged Library V11</title>
<style>
    body { font-family: 'Segoe UI', sans-serif; max-width: 1200px; margin: 0 auto; padding: 20px; }
    table { border-collapse: collapse; width: 100%; margin-bottom: 50px; font-size: 13px; }
    th, td { border: 1px solid #ccc; padding: 6px; text-align: left; vertical-align: top; }
    th { background: #f0f0f0; position: sticky; top: 0; }
    .doc-box { border: 2px solid #333; margin: 50px 0; padding: 20px; border-radius: 8px; }
    .doc-meta { background: #eee; padding: 10px; margin-bottom: 20px; }
    
    .st-strict { background: #d4edda; color: #155724; padding: 1px 4px; border-radius: 3px; font-weight: bold; }
    .st-warn { background: #fff3cd; color: #856404; padding: 1px 4px; border-radius: 3px; }
    .st-err { background: #f8d7da; color: #721c24; padding: 1px 4px; border-radius: 3px; }
    
    .att-list { margin: 0; padding-left: 15px; }
    .att-list li { margin-bottom: 4px; }
    .attachment-section { border-top: 1px dashed #ccc; margin-top: 20px; padding-top: 10px; }
    .path-text { font-family: monospace; font-size: 0.85em; color: #555; background: #f9f9f9; padding: 2px; border: 1px solid #eee; display: block; margin-top: 4px;}
    .att-link { color: #0366d6; text-decoration: none; font-weight: bold; }
    .att-link:hover { text-decoration: underline; background-color: #e6f7ff; }
</style>
</head>
<body>
<h1>Zotero Knowledge Base (V11)</h1>
<h2>1. Table of Contents</h2>
<table>
    <thead>
        <tr>
            <th>#</th>
            <th>Year</th>
            <th>Title (Click)</th>
            <th>Journal</th>
            <th>Key</th>
            <th>Attachments (Key : Status)</th>
        </tr>
    </thead>
    <tbody>
""")
        
        for idx, item in enumerate(kb_data):
            title_cell = item['Title']
            if item.get('has_html', False):
                title_cell = f"<a href='#{item['Parent Key']}'>{html.escape(item['Title'])}</a>"
            
            att_cell = ""
            if item.get('attachments'):
                att_cell = "<ul class='att-list'>"
                for att in item['attachments']:
                    st = att['status']
                    st_class = "st-warn"
                    if "Strict" in st: st_class = "st-strict"
                    elif "Error" in st or "Empty" in st: st_class = "st-err"
                    
                    att_id_link = f"att_{att['key']}"
                    att_cell += f"<li><a href='#{att_id_link}' class='att-link'>{att['key']}</a>: <span class='{st_class}'>{st}</span></li>"
                att_cell += "</ul>"
            else:
                att_cell = "<span style='color:gray'>No HTML</span>"
            
            f.write(f"<tr>")
            f.write(f"<td>{idx+1}</td>")
            f.write(f"<td>{html.escape(item['Year'])}</td>")
            f.write(f"<td>{title_cell}</td>")
            f.write(f"<td>{html.escape(item['Journal Abbr'])}</td>")
            f.write(f"<td>{item['Parent Key']}</td>")
            f.write(f"<td>{att_cell}</td>")
            f.write(f"</tr>\n")

        f.write("</tbody></table>\n<hr>\n<h2>2. Documents</h2>\n")
        
        for item in kb_data:
            if item.get('has_html', False):
                f.write(f"""
<div id="{item['Parent Key']}" class="doc-box">
    <div class="doc-meta">
        <h3>{html.escape(item['Title'])}</h3>
        <p>
           <strong>Year:</strong> {item['Year']} | 
           <strong>Journal:</strong> {html.escape(item['Journal Abbr'])}<br>
           <strong>Key:</strong> {item['Parent Key']}
        </p>
        <a href="#">↑ Back to Table of Contents</a>
    </div>
""")
                for idx, att in enumerate(item['attachments']):
                    content, status = clean_html_content(att['path'])
                    abs_path = os.path.abspath(att['path'])
                    att_div_id = f"att_{att['key']}"
                    f.write(f"""
    <div id="{att_div_id}" class="attachment-section">
        <p>
            <strong>Attachment {idx+1}:</strong> {att['filename']} <span style="font-size:0.8em; color:gray;">[{status}]</span>
            <span class="path-text">{abs_path}</span>
        </p>
        <div class="doc-content">
            {content}
        </div>
    </div>
""")
                f.write("</div>")
        
        f.write("</body></html>")

    print(f"完成！文件已生成: {os.path.abspath(OUTPUT_FILE)}")
    conn.close()

if __name__ == "__main__":
    main()