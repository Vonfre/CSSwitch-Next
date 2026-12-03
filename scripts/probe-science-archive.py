#!/usr/bin/env python3
"""Exercise the installed native importer in isolated databases, never the live DB."""
from contextlib import nullcontext
import base64
import importlib.util
import json
from pathlib import Path
import shutil
import sqlite3
import tempfile
import time
import uuid

spec = importlib.util.spec_from_file_location('science_archive', Path(__file__).with_name('science_archive.py'))
a = importlib.util.module_from_spec(spec); spec.loader.exec_module(a)


def empty_database(schema_source, path):
    with a.closing(a.connect(schema_source)) as src, a.closing(sqlite3.connect(path)) as dst:
        for (ddl,) in src.execute("SELECT sql FROM sqlite_master WHERE sql IS NOT NULL AND type IN ('table','index') AND name NOT LIKE 'sqlite_%' ORDER BY CASE type WHEN 'table' THEN 0 ELSE 1 END"):
            dst.execute(ddl)
        for t in ('__drizzle_migrations','db_layout'):
            values = list(src.execute('SELECT * FROM '+t))
            if values:dst.executemany('INSERT INTO '+t+' VALUES ('+','.join('?' for _ in values[0])+')',values)
        dst.commit()


def fixture(schema_source, root):
    root.mkdir(parents=True)
    dbpath=root/'operon-cli.db';empty_database(schema_source,dbpath)
    pid='proj_'+uuid.uuid4().hex[:12]; fid=str(uuid.uuid4()); child=str(uuid.uuid4()); aid=str(uuid.uuid4()); uploads=str(uuid.uuid4())
    timestamp=int(time.time()*1000)
    vids=[str(uuid.uuid4()),str(uuid.uuid4())]
    with a.closing(sqlite3.connect(dbpath)) as db:
        db.execute('INSERT INTO projects(id,name,created_at,updated_at,uploads_frame_id) VALUES (?,?,?,?,?)',[pid,'CSSwitch 完整导入测试',timestamp,timestamp,uploads])
        for id_,parent,name in [(fid,None,'主会话'),(child,fid,'子会话'),(uploads,None,'Uploaded files')]:
            db.execute('INSERT INTO frames(id,agent_name,status,created_at,updated_at,conversation_type,project_id,parent_frame_id,root_frame_id,name,is_hidden) VALUES (?,?,?,?,?,?,?,?,?,?,?)',
                       [id_,'UPLOADS' if id_==uploads else 'OPERON','completed',timestamp,timestamp,'uploads' if id_==uploads else 'agent',pid,parent,fid if parent else id_,name,int(parent is not None)])
        db.execute('UPDATE frames SET task_summary=?,last_user_message_at=?,model=? WHERE id=?',
                   ['CSSwitch 合成会话恢复验证',timestamp,'claude-sonnet-5-5',fid])
        db.execute('INSERT INTO artifacts(id,project_id,root_frame_id,filename,created_at,is_user_upload,is_ephemeral,sort_order,latest_version_id) VALUES (?,?,?,?,?,?,?,?,?)',[aid,pid,fid,'result.txt',1,0,0,0,vids[1]])
        for i,vid in enumerate(vids,1):
            rel=f'{pid}/{aid}/v{i:08x}_result.txt';p=root/'artifacts'/rel;p.parent.mkdir(parents=True,exist_ok=True);p.write_text('结果 '+str(i))
            db.execute('INSERT INTO artifact_versions(id,artifact_id,version_number,content_type,size_bytes,checksum,storage_path,created_at,is_intermediate,frame_id) VALUES (?,?,?,?,?,?,?,?,?,?)',[vid,aid,i,'text/plain',p.stat().st_size,a.sha(p),rel,1,0,fid])
        image=root/'tool-results'/fid/'图像.png';image.parent.mkdir(parents=True)
        image.write_bytes(base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aZ1sAAAAASUVORK5CYII='))
        hashed_image=image.parent/'images'/(a.sha(image)+'.png');hashed_image.parent.mkdir()
        image.rename(hashed_image);image=hashed_image
        messages=[{'role':'user','content':[{'type':'text','text':'长消息测试：'+'完整历史'*20000}]},
                  {'role':'assistant','content':[{'type':'tool_use','id':'tool-1','name':'read_file','input':{'artifact_id':aid}}]},
                  {'role':'user','content':[{'type':'tool_result','tool_use_id':'tool-1','content':'读取成功'},{'type':'image','source':{'type':'_disk_ref','path':str(image)}}]},
                  {'role':'assistant','content':[{'type':'text','text':'验证完成'}]}]
        messages[2]['_cell_images'] = {'tool-1': [{'sha256': a.sha(image), 'filename': image.name,
                                                'content_type': 'image/png', 'width': 1, 'height': 1}]}
        for i,m in enumerate(messages):
            db.execute('INSERT INTO frame_messages(frame_id,idx,msg_json,msg_uuid) VALUES (?,?,?,?)',[fid,i,json.dumps(m,ensure_ascii=False),str(uuid.uuid4())])
        db.execute('INSERT INTO frame_messages(frame_id,idx,msg_json,msg_uuid) VALUES (?,?,?,?)',[child,0,json.dumps({'role':'assistant','content':'子代理结果'}),str(uuid.uuid4())])
        context={'_branch_meta':{'active_branch_id':'br_11111111','branches':{'br_11111111':{'name':'主线'},'br_22222222':{'name':'历史'}}},'_running_children':[]}
        db.execute('INSERT INTO frame_blobs(frame_id,kind,updated_at,body) VALUES (?,?,?,?)',[fid,'context',1,json.dumps(context)])
        db.execute('INSERT INTO frame_branch_archives(frame_id,branch_id,payload,updated_at) VALUES (?,?,?,?)',[fid,'br_22222222',json.dumps(messages),1])
        db.commit()
    return dbpath,pid


def main():
    repo=Path(__file__).resolve().parents[1]
    output=repo/'artifacts/science-archive';output.mkdir(parents=True,exist_ok=True)
    manager=a.ArchiveManager(output/'config',progress=lambda s:print(s,flush=True))
    real_db=manager.target()/'operon-cli.db'
    reports=[]
    with nullcontext(tempfile.mkdtemp(dir=output)) as temp:
        root=Path(temp)
        source,pid=fixture(real_db,root/'synthetic')
        package=output/('synthetic-'+uuid.uuid4().hex[:8]+'.zip')
        exported=a.export_project(source,pid,package,manager.progress)
        work=root/'work';work.mkdir()
        baseline=work/'before.db';a.snapshot(real_db,baseline)
        prepared=a.prepare(package,baseline,root/'destination',work,manager.progress)
        verified=a.native_trial(manager.location['binary'],prepared,baseline,work,manager.progress)
        reports.append({'kind':'synthetic','export':exported,'verification':verified})
        shutil.copyfile(work/'native-import.log',output/'synthetic-native-import.log')
        shutil.rmtree(root)
    a.save(output/'roundtrip-report.json',{'passed':True,'reports':reports})
    print(json.dumps({'passed':True,'report':str(output/'roundtrip-report.json'),'results':reports},ensure_ascii=False),flush=True)


if __name__=='__main__':main()
