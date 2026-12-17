// Execute compiled plugin/main.js against a minimal FairyGUI host for v0.21.2 move_resource.
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const assert = require('node:assert/strict');

const code = fs.readFileSync(path.join(__dirname, '../plugin/main.js'), 'utf8').split('App.add_onUpdate(onUpdate);')[0];
const list = arr => ({
    get Count() { return arr.length; },
    get_Item(i) { return arr[i]; },
    Add(v) { arr.push(v); }
});

class XmlNode {
    constructor(name = 'node', attrs = {}, children = []) {
        this.name = name;
        this.attrs = { ...attrs };
        this.children = children;
        this.elements = list(this.children);
    }
    GetAttribute(key) { return Object.prototype.hasOwnProperty.call(this.attrs, key) ? this.attrs[key] : null; }
    GetNode(tag) { return this.children.find(c => c.name === tag) || null; }
}

function parseSimpleXml(text) {
    const resMatch = /<resources>([\s\S]*?)<\/resources>/.exec(String(text || ''));
    const children = [];
    if (resMatch) {
        const tagRe = /<([a-zA-Z0-9_]+)\s+([^>]*?)\/>/g;
        let m;
        while ((m = tagRe.exec(resMatch[1])) !== null) {
            const attrs = {};
            const attrRe = /([a-zA-Z0-9_]+)="([^"]*)"/g;
            let am;
            while ((am = attrRe.exec(m[2])) !== null) attrs[am[1]] = am[2];
            children.push(new XmlNode(m[1], attrs, []));
        }
    }
    return new XmlNode('packageDescription', {}, [new XmlNode('resources', {}, children)]);
}

function normPath(p) {
    const raw = String(p || '').trim().replace(/\\/g, '/').replace(/^\/+|\/+$/g, '');
    return raw ? `/${raw}/` : '/';
}

function makeHarness() {
    const files = new Map();
    const dirs = new Set();
    const openDocs = new Map();
    let hasUnsavedDocs = false;
    let saveAllCalled = 0;
    let nextNewId = 100;
    let dropPackageXmlOnSave = false;
    let skipDiskMove = false;
    const referenceMap = new Map(); // oldUrl -> [{ ownerPkg }]

    const keyOf = p => path.resolve(p).toLowerCase();
    const putFile = (p, content = 'data') => {
        const full = path.resolve(p);
        dirs.add(keyOf(path.dirname(full)));
        files.set(keyOf(full), { path: full, content });
    };
    const delFile = p => files.delete(keyOf(p));
    const hasFile = p => files.has(keyOf(p));
    const putDir = p => dirs.add(keyOf(p));
    const hasDir = p => dirs.has(keyOf(p));

    function makeItem(pkg, opts) {
        const item = {
            owner: pkg,
            id: opts.id,
            name: opts.name,
            title: opts.name,
            fileName: opts.fileName || opts.name,
            type: opts.type || 'image',
            path: normPath(opts.path || '/'),
            width: opts.width || 64,
            height: opts.height || 64,
            exported: opts.exported !== false,
            folderAtlas: '',
            branch: opts.branch || '',
            isRoot: Boolean(opts.isRoot),
            isBranchRoot: Boolean(opts.isBranchRoot),
            get file() {
                if (this.isRoot) return pkg.basePath;
                const rel = normPath(this.path).replace(/^\/+|\/+$/g, '');
                return rel ? path.join(pkg.basePath, rel, this.fileName) : path.join(pkg.basePath, this.fileName);
            },
            GetURL() { return `ui://${pkg.id}${this.id}`; },
            SetChanged() {}
        };
        if (item.type === 'folder') {
            putDir(item.file);
        } else if (!item.isRoot && opts.createDisk !== false) {
            putFile(item.file, opts.content || `content:${item.id}`);
        }
        return item;
    }

    function makePackage(id, name, basePath) {
        putDir(basePath);
        const items = [];
        const pkg = {
            id,
            name,
            basePath: path.resolve(basePath),
            opened: true,
            changed: false,
            saveCount: 0,
            items: list(items),
            _items: items,
            rootItem: null,
            EnsureOpen() { this.opened = true; },
            SetChanged() { this.changed = true; },
            GetItem(itemId) { return items.find(i => i.id === itemId) || null; },
            FindItemByName(itemName) { return items.find(i => i.name === itemName) || null; },
            GetItemByPath(p) {
                const target = normPath(p);
                if (target === '/') return this.rootItem;
                return items.find(i => i.type === 'folder' && normPath(`${normPath(i.path)}${i.name}`) === target)
                    || items.find(i => normPath(`${normPath(i.path)}${i.name}`) === target)
                    || null;
            },
            EnsurePathExists(p, allowCreate) {
                const target = normPath(p);
                if (target === '/') return this.rootItem;
                let existing = this.GetItemByPath(target);
                if (existing) return existing;
                if (!allowCreate) return null;
                const parts = target.replace(/^\/+|\/+$/g, '').split('/');
                let cur = '/';
                let last = this.rootItem;
                for (const part of parts) {
                    const full = normPath(`${cur}${part}`);
                    let folder = this.GetItemByPath(full);
                    if (!folder) {
                        folder = makeItem(this, { id: `fld_${nextNewId++}`, name: part, fileName: part, type: 'folder', path: cur });
                        items.push(folder);
                    }
                    cur = full;
                    last = folder;
                }
                return last;
            },
            RenameItem(item, newName) {
                const oldFile = item.file;
                const ext = path.extname(item.fileName);
                item.name = newName;
                item.fileName = item.type === 'folder' ? newName : `${newName}${ext}`;
                if (item.type !== 'folder' && hasFile(oldFile)) {
                    const data = files.get(keyOf(oldFile)).content;
                    delFile(oldFile);
                    putFile(item.file, data);
                }
            },
            MoveItem(item, targetPath) {
                const normalized = normPath(targetPath);
                if (item.type === 'folder') {
                    const oldPrefix = normPath(`${normPath(item.path)}${item.name}`);
                    const newPrefix = normPath(`${normalized}${item.name}`);
                    item.path = normalized;
                    putDir(item.file);
                    for (const child of items) {
                        if (child === item || child.isRoot) continue;
                        const cp = normPath(child.path);
                        if (cp === oldPrefix || cp.startsWith(oldPrefix)) {
                            const oldChildFile = child.file;
                            child.path = newPrefix + cp.slice(oldPrefix.length);
                            if (child.type === 'folder') {
                                putDir(child.file);
                            } else if (!skipDiskMove && hasFile(oldChildFile)) {
                                const data = files.get(keyOf(oldChildFile)).content;
                                delFile(oldChildFile);
                                putFile(child.file, data);
                            }
                        }
                    }
                    return;
                }
                const oldFile = item.file;
                item.path = normalized;
                if (!skipDiskMove && hasFile(oldFile)) {
                    const data = files.get(keyOf(oldFile)).content;
                    delFile(oldFile);
                    putFile(item.file, data);
                }
            },
            Save() {
                this.saveCount++;
                this.changed = false;
                if (dropPackageXmlOnSave) return;
                const xmlLines = items
                    .filter(i => !i.isRoot && i.type !== 'folder')
                    .map(i => `    <${i.type} id="${i.id}" name="${i.fileName}" path="${normPath(i.path)}"${i.exported ? ' exported="true"' : ''}/>`);
                const content = `<?xml version="1.0" encoding="utf-8"?>\n<packageDescription id="${this.id}">\n  <resources>\n${xmlLines.join('\n')}\n  </resources>\n</packageDescription>`;
                putFile(path.join(this.basePath, 'package.xml'), content);
            }
        };
        pkg.rootItem = makeItem(pkg, { id: '', name: '', fileName: '', type: 'folder', path: '/', isRoot: true, createDisk: false });
        pkg.Save();
        return pkg;
    }

    const pkgA = makePackage('pkgA', 'MainPkg', 'C:/MockUI/assets/MainPkg');
    const pkgB = makePackage('pkgB', 'TargetPkg', 'C:/MockUI/assets/TargetPkg');
    const pkgC = makePackage('pkgC', 'RefPkg', 'C:/MockUI/assets/RefPkg');
    const packages = [pkgA, pkgB, pkgC];

    // Seed resources in pkgA and pkgB
    const imgIcon = makeItem(pkgA, { id: 'img01', name: 'HeroIcon', fileName: 'HeroIcon.png', type: 'image', path: '/' });
    const imgDep = makeItem(pkgA, { id: 'dep01', name: 'FrameBg', fileName: 'FrameBg.png', type: 'image', path: '/Shared/', exported: false });
    const compCard = makeItem(pkgA, { id: 'cmp01', name: 'HeroCard', fileName: 'HeroCard.xml', type: 'component', path: '/Cards/' });
    const imgClash = makeItem(pkgA, { id: 'cls01', name: 'heroicon', fileName: 'heroicon.png', type: 'image', path: '/Clash/' });
    const fldGroup = makeItem(pkgA, { id: 'fld01', name: 'Avatars', fileName: 'Avatars', type: 'folder', path: '/' });
    const imgInFolder = makeItem(pkgA, { id: 'img02', name: 'AvatarA', fileName: 'AvatarA.png', type: 'image', path: '/Avatars/' });
    const imgBranch = makeItem(pkgA, { id: 'br001', name: 'BranchOnly', fileName: 'BranchOnly.png', type: 'image', path: '/', branch: 'en' });
    pkgA._items.push(imgIcon, imgDep, compCard, imgClash, fldGroup, imgInFolder, imgBranch);
    pkgA.Save();

    const imgExistingB = makeItem(pkgB, { id: 'bex01', name: 'HeroIcon', fileName: 'HeroIcon.png', type: 'image', path: '/Existing/' });
    pkgB._items.push(imgExistingB);
    pkgB.Save();

    // Register cross-package dependency (HeroCard depends on FrameBg when seekLevel >= 1)
    const depMap = new Map([[compCard.id, [imgDep]]]);

    class CopyHandler {
        constructor() {
            this._deps = [];
            this.resultList = list(this._deps);
            this.existsItemCount = 0;
        }
        InitWithItems(sourceList, targetPkg, targetPath, seekLevel) {
            this._deps.length = 0;
            this.existsItemCount = 0;
            const normTarget = normPath(targetPath);
            for (let i = 0; i < sourceList.Count; i++) {
                const src = sourceList.get_Item(i);
                this._deps.push({ item: src, isSource: true, targetPath: normTarget, refCount: 0 });
                if (seekLevel >= 1 && depMap.has(src.id)) {
                    for (const d of depMap.get(src.id)) {
                        this._deps.push({ item: d, isSource: false, targetPath: normTarget, refCount: 1 });
                    }
                }
            }
            for (const dep of this._deps) {
                const dup = targetPkg._items.find(c =>
                    normPath(c.path) === dep.targetPath
                    && c.fileName.toLowerCase() === dep.item.fileName.toLowerCase()
                );
                if (dup) this.existsItemCount++;
            }
        }
        Copy(targetPkg, overrideOption, isMove) {
            for (const dep of this._deps) {
                const src = dep.item;
                const srcPkg = src.owner;
                const targetPath = dep.targetPath;
                const dup = targetPkg._items.find(c =>
                    normPath(c.path) === targetPath
                    && c.fileName.toLowerCase() === src.fileName.toLowerCase()
                );
                if (dup && overrideOption === 2) {
                    // SKIP
                    continue;
                }
                if (dup && overrideOption === 1) {
                    // REPLACE
                    const content = hasFile(src.file) ? files.get(keyOf(src.file)).content : 'replaced';
                    putFile(dup.file, content);
                    if (isMove) {
                        const idx = srcPkg._items.indexOf(src);
                        if (idx >= 0) srcPkg._items.splice(idx, 1);
                        if (!skipDiskMove) delFile(src.file);
                    }
                    continue;
                }
                let finalName = src.name;
                let finalFileName = src.fileName;
                if (dup && overrideOption === 0) {
                    const ext = path.extname(src.fileName);
                    finalName = `${src.name}_1`;
                    finalFileName = `${finalName}${ext}`;
                }
                const newItem = makeItem(targetPkg, {
                    id: `mv${nextNewId++}`,
                    name: finalName,
                    fileName: finalFileName,
                    type: src.type,
                    path: targetPath,
                    exported: src.exported,
                    createDisk: !skipDiskMove
                });
                targetPkg._items.push(newItem);
                if (isMove) {
                    const idx = srcPkg._items.indexOf(src);
                    if (idx >= 0) srcPkg._items.splice(idx, 1);
                    if (!skipDiskMove) delFile(src.file);
                }
            }
        }
    }
    CopyHandler.OverrideOption = { RENAME: 0, REPLACE: 1, SKIP: 2 };

    class DependencyQuery {
        constructor() {
            this._refs = [];
            this.references = list(this._refs);
        }
        QueryReferences(_project, url) {
            this._refs.length = 0;
            for (const r of (referenceMap.get(url) || [])) this._refs.push(r);
        }
    }
    DependencyQuery.SeekLevel = { SELECTION: 0, SAME_PACKAGE_BUT_NOT_EXPORTED: 1, SAME_PACKAGE: 2, ALL: 3 };

    const project = {
        id: 'proj1',
        name: 'MockProject',
        type: 'Unity',
        versionCode: 1,
        opened: true,
        basePath: 'C:/MockUI',
        assetsPath: 'C:/MockUI/assets',
        settingsPath: 'C:/MockUI/settings',
        activeBranch: '',
        allPackages: list(packages),
        SetChanged() {},
        Save() {},
        GetPackage(id) { return packages.find(p => p.id === id) || null; },
        GetPackageByName(name) { return packages.find(p => p.name === name) || null; },
        GetItem(pkgId, itemId) {
            const p = this.GetPackage(pkgId);
            return p ? p.GetItem(itemId) : null;
        },
        GetItemByURL(url) {
            for (const p of packages) {
                for (const item of p._items) {
                    if (item.GetURL() === url) return item;
                }
            }
            return null;
        }
    };

    const App = {
        project,
        activeDoc: null,
        docView: {
            FindDocument(url) { return openDocs.get(url) || null; },
            HasUnsavedDocuments() { return hasUnsavedDocs; },
            SaveAllDocuments() { saveAllCalled++; hasUnsavedDocs = false; }
        },
        consoleView: { Log() {}, LogError() {} },
        pluginManager: { allPlugins: list([]) },
        add_onUpdate() {},
        add_onProjectOpened() {},
        add_onProjectClosed() {}
    };

    const List$1 = function () {
        const arr = [];
        return list(arr);
    };

    const sandbox = {
        exports: {},
        require: name => {
            if (name === 'puerts') {
                return {
                    $generic: () => List$1,
                    $typeof: x => x,
                    $promise: p => Promise.resolve(p)
                };
            }
            throw new Error(`Unexpected require: ${name}`);
        },
        CS: {
            UnityEngine: { Application: { runInBackground: false }, Vector2: function (x, y) { this.x = x; this.y = y; } },
            FairyGUI: { Utils: { XML: function (text) { return parseSimpleXml(text); } } },
            System: {
                Array: { CreateInstance: () => ({ SetValue() {} }) },
                String: {},
                Collections: { Generic: { List$1 } },
                IO: {
                    Path: {
                        DirectorySeparatorChar: '\\',
                        Combine: (...parts) => path.join(...parts),
                        GetFullPath: p => path.resolve(p),
                        GetDirectoryName: p => path.dirname(p),
                        GetExtension: p => path.extname(p),
                        GetFileName: p => path.basename(p),
                        GetFileNameWithoutExtension: p => path.basename(p, path.extname(p)),
                        IsPathRooted: p => path.isAbsolute(p)
                    },
                    File: {
                        Exists: p => hasFile(p),
                        ReadAllText: p => {
                            if (!hasFile(p)) throw new Error(`File not found: ${p}`);
                            return files.get(keyOf(p)).content;
                        },
                        WriteAllText: (p, text) => putFile(p, text),
                        Delete: p => delFile(p),
                        Move: (src, dst) => {
                            const data = files.get(keyOf(src)).content;
                            delFile(src);
                            putFile(dst, data);
                        }
                    },
                    Directory: {
                        Exists: p => hasDir(p),
                        CreateDirectory: p => putDir(p),
                        GetFiles: () => ({ Length: 0, GetValue: () => '' })
                    },
                    FileInfo: function () {},
                    SearchOption: { AllDirectories: 1 }
                }
            },
            FairyEditor: {
                App,
                FPackageItemType: { IMAGE: 'image', COMPONENT: 'component', FOLDER: 'folder', SPINE: 'spine', MOVIECLIP: 'movieclip', FONT: 'font', SOUND: 'sound' },
                FPackageItem: function () {},
                CopyHandler,
                DependencyQuery
            }
        },
        console,
        Date,
        JSON,
        Math,
        Number,
        Object,
        Array,
        String,
        Boolean,
        Error,
        Set,
        WeakMap,
        Promise,
        Uint8Array,
        DataView,
        RegExp,
        isFinite
    };

    const ctx = vm.createContext(sandbox);
    vm.runInContext(code, ctx);
    return {
        ctx,
        pkgA,
        pkgB,
        pkgC,
        items: { imgIcon, imgDep, compCard, imgClash, fldGroup, imgInFolder, imgBranch, imgExistingB },
        hasFile,
        hasDir,
        openDocs,
        referenceMap,
        setUnsavedDocs(v) { hasUnsavedDocs = v; },
        setDropPackageXmlOnSave(v) { dropPackageXmlOnSave = v; },
        setSkipDiskMove(v) { skipDiskMove = v; },
        getSaveAllCalled() { return saveAllCalled; },
        call(action, params) { return ctx.handleCommand({ id: 'req-1', action, params, protocolVersion: '2.0' }); }
    };
}

// 1. 同包移动：自动创建子目录、保留 ID/URL、保存并回读 package.xml 与磁盘文件
{
    const h = makeHarness();
    const oldFile = h.items.imgIcon.file;
    const res = h.call('move_resource', {
        url: 'ui://pkgAimg01',
        targetFolder: 'Icons/NewGroup',
        createFolders: true,
        save: true
    });
    assert.equal(res.operation, 'moved');
    assert.equal(res.mode, 'same_package');
    assert.equal(res.changed, true);
    assert.equal(res.urlChanged, false);
    assert.equal(res.oldUrl, 'ui://pkgAimg01');
    assert.equal(res.newUrl, 'ui://pkgAimg01');
    assert.equal(res.targetFolder, '/Icons/NewGroup/');
    assert.equal(res.saved, true);
    assert.equal(res.persisted, true);
    assert.equal(res.diskWrite, true);
    assert.equal(res.undoable, false);
    assert.equal(JSON.stringify(res.savedPackages), JSON.stringify(['MainPkg']));
    assert.equal(h.hasFile(oldFile), false);
    assert.equal(h.hasFile(h.items.imgIcon.file), true);
}

// 2. 同包同目录幂等空操作（无变更、不重复写盘）
{
    const h = makeHarness();
    const beforeSaves = h.pkgA.saveCount;
    const res = h.call('move_resource', {
        packageName: 'MainPkg',
        itemName: 'HeroIcon',
        targetFolder: '/'
    });
    assert.equal(res.operation, 'noop');
    assert.equal(res.changed, false);
    assert.equal(res.saved, false);
    assert.equal(res.persisted, true);
    assert.equal(h.pkgA.saveCount, beforeSaves);
}

// 3. 同包冲突：大小写不敏感碰撞 error 拒绝零写入，skip 跳过，auto_rename 改名并移动，replace 拒绝
{
    const h = makeHarness();
    assert.throws(
        () => h.call('move_resource', { url: 'ui://pkgAimg01', targetFolder: '/Clash/', conflictPolicy: 'error' }),
        err => err.code === 'resource_conflict'
    );
    assert.equal(h.items.imgIcon.path, '/');

    const skipped = h.call('move_resource', { url: 'ui://pkgAimg01', targetFolder: '/Clash/', conflictPolicy: 'skip' });
    assert.equal(skipped.operation, 'skipped');
    assert.equal(skipped.changed, false);
    assert.equal(skipped.skipped, true);
    assert.equal(h.items.imgIcon.path, '/');

    assert.throws(
        () => h.call('move_resource', { url: 'ui://pkgAimg01', targetFolder: '/Clash/', conflictPolicy: 'replace' }),
        /不支持 conflictPolicy=replace/
    );

    const renamed = h.call('move_resource', { url: 'ui://pkgAimg01', targetFolder: '/Clash/', conflictPolicy: 'auto_rename' });
    assert.equal(renamed.operation, 'moved');
    assert.equal(renamed.autoRenamed, true);
    assert.equal(renamed.after.name, 'HeroIcon_1');
    assert.equal(renamed.after.path, '/Clash/');
}

// 4. 同包移动目录：允许合法子目录，拒绝移动到自身或子目录
{
    const h = makeHarness();
    assert.throws(
        () => h.call('move_resource', { packageName: 'MainPkg', itemId: 'fld01', targetFolder: '/Avatars/Sub' }),
        err => err.code === 'invalid_move_target'
    );
    const movedDir = h.call('move_resource', { packageName: 'MainPkg', itemId: 'fld01', targetFolder: '/Archived/' });
    assert.equal(movedDir.operation, 'moved');
    assert.equal(h.items.fldGroup.path, '/Archived/');
    assert.equal(h.items.imgInFolder.path, '/Archived/Avatars/');
    assert.equal(h.hasFile(h.items.imgInFolder.file), true);
}

// 5. 跨包移动：携带依赖、更新 URL、同步保存源/目标/引用方包并校验 package.xml
{
    const h = makeHarness();
    h.referenceMap.set('ui://pkgAcmp01', [{ ownerPkg: h.pkgC }]);
    const oldCardFile = h.items.compCard.file;
    const oldDepFile = h.items.imgDep.file;
    const res = h.call('move_resource', {
        url: 'ui://pkgAcmp01',
        targetPackage: 'TargetPkg',
        targetFolder: '/Migrated/',
        dependencyMode: 'same_package_unexported',
        save: true
    });
    assert.equal(res.operation, 'moved');
    assert.equal(res.mode, 'cross_package');
    assert.equal(res.changed, true);
    assert.equal(res.urlChanged, true);
    assert.equal(res.oldUrl, 'ui://pkgAcmp01');
    assert.ok(res.newUrl.startsWith('ui://pkgB'));
    assert.equal(res.movedItems.length, 2);
    assert.equal(res.updatedReferenceCount, 1);
    assert.equal(res.saved, true);
    assert.equal(res.persisted, true);
    assert.ok(res.savedPackages.includes('MainPkg'));
    assert.ok(res.savedPackages.includes('TargetPkg'));
    assert.ok(res.savedPackages.includes('RefPkg'));
    assert.equal(h.pkgA.GetItem('cmp01'), null);
    assert.equal(h.pkgA.GetItem('dep01'), null);
    assert.equal(h.hasFile(oldCardFile), false);
    assert.equal(h.hasFile(oldDepFile), false);
}

// 6. 跨包冲突：error 零写入拒绝、skip 跳过、auto_rename、replace
{
    const h = makeHarness();
    assert.throws(
        () => h.call('move_resource', { url: 'ui://pkgAimg01', targetPackage: 'TargetPkg', targetFolder: '/Existing/', conflictPolicy: 'error' }),
        err => err.code === 'resource_conflict'
    );
    assert.ok(h.pkgA.GetItem('img01'));

    const skipped = h.call('move_resource', { url: 'ui://pkgAimg01', targetPackage: 'TargetPkg', targetFolder: '/Existing/', conflictPolicy: 'skip' });
    assert.equal(skipped.operation, 'skipped');
    assert.equal(skipped.changed, false);
    assert.ok(h.pkgA.GetItem('img01'));

    const autoRenamed = h.call('move_resource', { url: 'ui://pkgAimg01', targetPackage: 'TargetPkg', targetFolder: '/Existing/', conflictPolicy: 'auto_rename' });
    assert.equal(autoRenamed.operation, 'moved');
    assert.equal(autoRenamed.autoRenamed, true);
    assert.equal(autoRenamed.after.name, 'HeroIcon_1');
    assert.equal(h.pkgA.GetItem('img01'), null);

    // replace 场景
    const h2 = makeHarness();
    const replaced = h2.call('move_resource', { url: 'ui://pkgAimg01', targetPackage: 'TargetPkg', targetFolder: '/Existing/', conflictPolicy: 'replace' });
    assert.equal(replaced.operation, 'moved');
    assert.equal(replaced.newUrl, 'ui://pkgBbex01');
    assert.equal(h2.pkgA.GetItem('img01'), null);
}

// 7. 安全守卫：脏文档、目录不存在且 createFolders=false、路径逃逸、分支资源、跨包文件夹、发布阻塞、持久化失败不伪报
{
    const h = makeHarness();
    // 自身脏文档拒绝
    h.openDocs.set('ui://pkgAcmp01', { isModified: true, displayTitle: 'HeroCard' });
    assert.throws(
        () => h.call('move_resource', { url: 'ui://pkgAcmp01', targetFolder: '/Moved/' }),
        err => err.code === 'document_dirty'
    );
    h.openDocs.clear();

    // 跨包时任意未保存文档拒绝
    h.setUnsavedDocs(true);
    assert.throws(
        () => h.call('move_resource', { url: 'ui://pkgAimg01', targetPackage: 'TargetPkg', targetFolder: '/Clean/' }),
        err => err.code === 'document_dirty'
    );
    h.setUnsavedDocs(false);

    // 目录不存在且 createFolders=false
    assert.throws(
        () => h.call('move_resource', { url: 'ui://pkgAimg01', targetFolder: '/Missing/', createFolders: false }),
        err => err.code === 'folder_not_found'
    );

    // 路径逃逸
    assert.throws(
        () => h.call('move_resource', { url: 'ui://pkgAimg01', targetFolder: '../Outside' }),
        /无效的包内目录/
    );

    // 分支资源拒绝
    assert.throws(
        () => h.call('move_resource', { url: 'ui://pkgAbr001', targetFolder: '/Moved/' }),
        err => err.code === 'unsupported_resource_type'
    );

    // 跨包文件夹拒绝
    assert.throws(
        () => h.call('move_resource', { packageName: 'MainPkg', itemId: 'fld01', targetPackage: 'TargetPkg', targetFolder: '/' }),
        err => err.code === 'unsupported_resource_type'
    );

    // 发布期间拒绝
    vm.runInContext('publishInProgress = true;', h.ctx);
    assert.throws(
        () => h.call('move_resource', { url: 'ui://pkgAimg01', targetFolder: '/Moved/' }),
        /发布进行中/
    );
    vm.runInContext('publishInProgress = false;', h.ctx);

    // 持久化回读失败不伪报成功
    h.setDropPackageXmlOnSave(true);
    assert.throws(
        () => h.call('move_resource', { url: 'ui://pkgAimg01', targetFolder: '/VerifyFail/', save: true }),
        err => err.code === 'persistence_failed' && err.details && err.details.mutationMayHaveOccurred === true
    );
}

console.log('resource_move_host_harness: all assertions passed');
