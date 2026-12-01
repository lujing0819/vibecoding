import re, sys, json, os

base = '/shared/doushouqi/static'
html = open(os.path.join(base, 'index.html'), encoding='utf-8').read()
css = open(os.path.join(base, 'style.css'), encoding='utf-8').read()
js = open(os.path.join(base, 'app.js'), encoding='utf-8').read()

problems = []

# 1. 引用路径
for ref in ['/static/style.css', '/static/app.js']:
    if ref not in html:
        problems.append('html 缺少引用 ' + ref)
if 'type="module"' in html:
    problems.append('html 使用了 type=module')
if re.search(r'(src|href)="(https?:)?//', html):
    problems.append('html 含外部地址')
if 'http://' in js or 'https://' in js:
    problems.append('js 含外部地址')
if re.search(r'@import|url\(\s*["\']?https?:', css):
    problems.append('css 含外部资源')
if 'cdn' in (html + css + js).lower():
    problems.append('含 cdn 字样')

# 2. 括号配平（js，跳过字符串/注释/正则粗略处理）
def check_brackets(src, name):
    stack = []
    pairs = {')': '(', ']': '[', '}': '{'}
    i = 0
    n = len(src)
    state = 'code'
    while i < n:
        c = src[i]
        nxt = src[i+1] if i+1 < n else ''
        if state == 'code':
            if c == '/' and nxt == '/':
                state = 'line'; i += 2; continue
            if c == '/' and nxt == '*':
                state = 'block'; i += 2; continue
            if c in '\'"`':
                state = c; i += 1; continue
            if c in '([{':
                stack.append((c, i))
            elif c in ')]}':
                if not stack:
                    problems.append('%s: 多余的 %s @%d' % (name, c, i))
                    return
                op, pos = stack.pop()
                if op != pairs[c]:
                    problems.append('%s: 括号不匹配 %s vs %s @%d' % (name, op, c, i))
                    return
        elif state == 'line':
            if c == '\n': state = 'code'
        elif state == 'block':
            if c == '*' and nxt == '/':
                state = 'code'; i += 2; continue
        else:  # 字符串
            if c == '\\':
                i += 2; continue
            if c == state:
                state = 'code'
        i += 1
    if stack:
        problems.append('%s: 未闭合 %r（%d 处）' % (name, stack[-1][0], len(stack)))
    if state in ('block',):
        problems.append('%s: 块注释未闭合' % name)

check_brackets(js, 'app.js')
check_brackets(css.replace('/*', '  ').replace('*/', '  '), 'style.css')

# 3. HTML id 与 js getElementById 对应
html_ids = set(re.findall(r'id="([^"]+)"', html))
js_ids = set(re.findall(r"getElementById\('([^']+)'\)", js))
missing = js_ids - html_ids
if missing:
    problems.append('js 引用了不存在的 id: ' + ', '.join(sorted(missing)))
unused = html_ids - js_ids
print('js 用到的 id 数量:', len(js_ids), '缺:', sorted(missing) or '无')
print('html id 未被 js 引用（可能由 CSS 使用）:', sorted(unused))

# 4. querySelector 检查
qs = re.findall(r"querySelector(?:All)?\('([^']+)'\)", js)
print('querySelector 使用:', qs)

# 5. 关键函数存在性
for fn in ['rankOf', 'inRiver', 'inTrap', 'canCapture', 'legalTargets', 'isRiver', 'jumpLanding',
           'isTargetAllowed', 'diffMoves', 'renderBoard', 'applyResponse', 'showToast']:
    if ('function ' + fn) not in js:
        problems.append('缺少函数 ' + fn)

# 6. API 路径
for ep in ["'/api/games'", "'/move'", "'/undo'", "'/reset'"]:
    if ep not in js:
        problems.append('缺少端点片段 ' + ep)

# 7. localStorage key
if 'localStorage' not in js:
    problems.append('未使用 localStorage')

# 8. 错误码全覆盖
codes = ['game_over','out_of_board','no_piece','not_your_turn','same_side','own_den','into_river',
         'not_adjacent','blocked_jump','cannot_capture','game_not_found','bad_request']
for c in codes:
    if c not in js:
        problems.append('错误码缺失 ' + c)

# 9. CSS 类名：js 里用到的 class 是否在 css 中定义（人工核对清单）
used_classes = set()
for m in re.findall(r"classList\.(?:add|toggle|remove)\('([^']+)'", js):
    used_classes.add(m)
for m in re.findall(r"className = '([^']+)'", js):
    used_classes.update(m.split())
for m in re.findall(r"className = cls", js):
    pass
css_classes = set(re.findall(r'\.([A-Za-z][\w-]*)', css))
undef = sorted(c for c in used_classes if c not in css_classes)
print('js 动态 class 未在 css 出现:', undef or '无')

# 10. 中文界面文字存在
if '红方走棋' not in js:
    problems.append('缺少轮次提示文案')

print('\n=== 问题 ===')
print('\n'.join(problems) if problems else '无')
print('\n文件大小: html=%d css=%d js=%d' % (len(html), len(css), len(js)))