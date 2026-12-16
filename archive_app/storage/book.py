"""Export the current chapter order without exposing notes or deleted stories."""
import io
import re
import zipfile
from html import escape

from archive_app.domain import core
from archive_app.common import Error


def export(db,p,query):
    kind=query.get('format','md')
    if kind not in ('md','txt','docx'): raise Error(422,'导出格式无效')
    title=core.get_project(db,p)['name']
    sections=[(1,title)]
    volume=None
    for s in db.execute("""SELECT * FROM stories WHERE project_id=? AND deleted_at IS NULL
                          ORDER BY sort_order,updated_at DESC,id""",(p,)):
        if query.get('branch') and query['branch']!=(s['branch'] or 'main'): continue
        if s['volume']!=volume:
            volume=s['volume']
            if volume: sections.append((2,volume))
        sections.append((3,s['name']))
        if query.get('summary')=='1' and s['summary']: sections.append((0,'摘要 · '+s['summary']))
        sections.append((0,s['content']))
    if kind=='docx':
        return title+'.docx','application/vnd.openxmlformats-officedocument.wordprocessingml.document',word(sections)
    raw='\n\n'.join(('#'*n+' ' if kind=='md' and n else '')+text for n,text in sections)
    return title+'.'+kind,('text/markdown' if kind=='md' else 'text/plain')+'; charset=utf-8',raw.encode('utf-8')


def word(sections):
    def paragraphs():
        for level,text in sections:
            for line in text.splitlines() or ['']:
                style=f'<w:pPr><w:outlineLvl w:val="{level-1}"/></w:pPr>' if level else ''
                fmt=f'<w:rPr><w:b/><w:sz w:val="{42-6*level}"/></w:rPr>' if level else ''
                clean=escape(re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]','',line))
                yield f'<w:p>{style}<w:r>{fmt}<w:t xml:space="preserve">{clean}</w:t></w:r></w:p>'
    output=io.BytesIO()
    with zipfile.ZipFile(output,'w',zipfile.ZIP_DEFLATED) as bundle:
        bundle.writestr('[Content_Types].xml','''<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
            <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
            <Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>''')
        bundle.writestr('_rels/.rels','''<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
            <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>''')
        bundle.writestr('word/document.xml','<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>'+
                        ''.join(paragraphs())+'</w:body></w:document>')
    return output.getvalue()
