// Execute compiled plugin/main.js against a minimal FairyGUI host for v0.21.4 copy_resource.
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
    let nextNewId = 200;
    let dropTargetXmlOnSave = false;
    let skipDiskCopy = false;
    let simulateSourceDeletionBug = false;
    const depMap = new Map(); // sourceItemId -> [depItem, ...]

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
            type: opts.type || 'component',
            path: normPath(opts.path || '/'),
            width: opts.width || 200,
            height: opts.height || 100,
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
            putFile(item.file, opts.content || `<component id="${item.id}"/>`);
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
                const existing = this.GetItemByPath(target);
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
                const oldFile = item.file;
                item.path = normalized;
                if (hasFile(oldFile)) {
                    const data = files.get(keyOf(oldFile)).content;
                    delFile(oldFile);
                    putFile(item.file, data);
                }
            },
            DuplicateItem(sourceItem, newName) {
                const ext = path.extname(sourceItem.fileName);
                const cloned = makeItem(this, {
                    id: `dup_${nextNewId++}`,
                    name: newName,
                    fileName: `${newName}${ext}`,
                    type: sourceItem.type,
                    path: sourceItem.path,
                    exported: sourceItem.exported,
                    createDisk: false
                });
                if (!skipDiskCopy && hasFile(sourceItem.file)) {
                    putFile(cloned.file, files.get(keyOf(sourceItem.file)).content);
                }
                if (simulateSourceDeletionBug) {
                    const idx = items.indexOf(sourceItem);
                    if (idx >= 0) items.splice(idx, 1);
                }
                items.push(cloned);
                return cloned;
            },
            Save() {
                this.saveCount++;
                const lines = [];
                for (const item of items) {
                    if (item.type === 'folder' || item.isRoot) continue;
                    if (dropTargetXmlOnSave && this === targetPkg && item.id.startsWith('copy_')) continue;
                    const expAttr = item.exported ? ' exported="true"' : '';
                    lines.push(`    <${item.type} id="${item.id}" name="${item.fileName}" path="${normPath(item.path)}"${expAttr}/>`);
                }
                const xmlText = `<?xml version="1.0" encoding="utf-8"?>\n<packageDescription id="${this.id}">\n  <resources>\n${lines.join('\n')}\n  </resources>\n</packageDescription>`;
                putFile(path.join(this.basePath, 'package.xml'), xmlText);
                this.changed = false;
            }
        };
        pkg.rootItem = makeItem(pkg, { id: `${id}_root`, name: '', fileName: '', type: 'folder', path: '/', isRoot: true, createDisk: false });
        return pkg;
    }

    const sourcePkg = makePackage('srcpkg01', 'SourcePkg', 'C:\\MockUI\\assets\\SourcePkg');
    const targetPkg = makePackage('dstpkg02', 'TargetPkg', 'C:\\MockUI\\assets\\TargetPkg');
    const packages = [sourcePkg, targetPkg];

    const compA = makeItem(sourcePkg, { id: 'cmpA', name: 'HeroCard', fileName: 'HeroCard.xml', type: 'component', path: '/Cards/', exported: true });
    const privBg = makeItem(sourcePkg, { id: 'imgP', name: 'CardBg', fileName: 'CardBg.png', type: 'image', path: '/Cards/Images/', exported: false });
    const pubIcon = makeItem(sourcePkg, { id: 'imgE', name: 'SharedIcon', fileName: 'SharedIcon.png', type: 'image', path: '/Shared/', exported: true });
    const folderItem = makeItem(sourcePkg, { id: 'fld1', name: 'Cards', fileName: 'Cards', type: 'folder', path: '/' });
    const branchItem = makeItem(sourcePkg, { id: 'br1', name: 'BranchCard', fileName: 'BranchCard.xml', type: 'component', path: '/Cards/', branch: 'en' });
    sourcePkg._items.push(folderItem, compA, privBg, pubIcon, branchItem);
    depMap.set('cmpA', [privBg, pubIcon]);

    sourcePkg.Save();
    targetPkg.Save();

    class MockCopyHandler {
        constructor() {
            this._deps = [];
            this.resultList = list(this._deps);
            this.existsItemCount = 0;
            this._targetPkg = null;
            this._targetPath = '/';
        }
        InitWithItems(sourceItems, dstPkg, dstPath, seekLevel) {
            this._deps.length = 0;
            this._targetPkg = dstPkg;
            this._targetPath = normPath(dstPath);
            this.existsItemCount = 0;
            const visited = new Set();
            const addDep = (it, isSource) => {
                if (visited.has(it.id)) return;
                visited.add(it.id);
                const tPath = isSource ? this._targetPath : this._targetPath;
                this._deps.push({ item: it, isSource, targetPath: tPath });
                const conflict = dstPkg._items.find(c => !c.isRoot && normPath(c.path) === tPath && c.name.toLowerCase() === it.name.toLowerCase());
                if (conflict) this.existsItemCount++;
            };
            for (let i = 0; i < sourceItems.Count; i++) {
                const src = sourceItems.get_Item(i);
                addDep(src, true);
                const deps = depMap.get(src.id) || [];
                for (const d of deps) {
                    if (seekLevel === 1 && !d.exported) addDep(d, false);
                    else if (seekLevel === 2) addDep(d, false);
                }
            }
        }
        Copy(dstPkg, overrideOption, isMove) {
            assert.equal(isMove, false, 'copy_resource 必须调用 CopyHandler.Copy(..., isMove=false)');
            for (const dep of this._deps) {
                const srcItem = dep.item;
                const tPath = normPath(dep.targetPath);
                const conflict = dstPkg._items.find(c => !c.isRoot && normPath(c.path) === tPath && c.name.toLowerCase() === srcItem.name.toLowerCase());
                if (conflict && overrideOption === 2) {
                    // SKIP
                    continue;
                }
                if (conflict && overrideOption === 1) {
                    // REPLACE
                    if (!skipDiskCopy && hasFile(srcItem.file)) {
                        putFile(conflict.file, files.get(keyOf(srcItem.file)).content);
                    }
                    continue;
                }
                let finalName = srcItem.name;
                if (conflict && overrideOption === 0) {
                    let n = 1;
                    while (dstPkg._items.some(c => !c.isRoot && normPath(c.path) === tPath && c.name.toLowerCase() === `${srcItem.name}(${n})`.toLowerCase())) n++;
                    finalName = `${srcItem.name}(${n})`;
                }
                const ext = path.extname(srcItem.fileName);
                const created = makeItem(dstPkg, {
                    id: `copy_${nextNewId++}`,
                    name: finalName,
                    fileName: `${finalName}${ext}`,
                    type: srcItem.type,
                    path: tPath,
                    exported: srcItem.exported,
                    createDisk: false
                });
                if (!skipDiskCopy && hasFile(srcItem.file)) {
                    putFile(created.file, files.get(keyOf(srcItem.file)).content);
                }
                dstPkg._items.push(created);
                if (simulateSourceDeletionBug) {
                    const idx = srcItem.owner._items.indexOf(srcItem);
                    if (idx >= 0) srcItem.owner._items.splice(idx, 1);
                }
            }
        }
    }
    MockCopyHandler.OverrideOption = { RENAME: 0, REPLACE: 1, SKIP: 2 };

    const CS = {
        System: {
            IO: {
                File: {
                    Exists: p => hasFile(p),
                    ReadAllText: p => {
                        const f = files.get(keyOf(p));
                        if (!f) throw new Error(`File not found: ${p}`);
                        return f.content;
                    },
                    WriteAllText: (p, c) => putFile(p, c),
                    Delete: p => delFile(p)
                },
                Directory: {
                    Exists: p => hasDir(p),
                    CreateDirectory: p => putDir(p)
                },
                Path: {
                    DirectorySeparatorChar: '\\',
                    Combine: (...parts) => path.join(...parts),
                    GetFullPath: p => path.resolve(p),
                    GetExtension: p => path.extname(p),
                    IsPathRooted: p => path.isAbsolute(p)
                },
                FileInfo: class { constructor(p) { this.Length = 10; } },
                SearchOption: { TopDirectoryOnly: 0 }
            },
            Collections: {
                Generic: {
                    List$1: class {
                        constructor() { this._arr = []; }
                        get Count() { return this._arr.length; }
                        get_Item(i) { return this._arr[i]; }
                        Add(v) { this._arr.push(v); }
                    }
                }
            },
            String: String,
            Array: Array,
            Diagnostics: { Process: { GetCurrentProcess: () => ({ Id: 1 }) } }
        },
        UnityEngine: {
            Application: { runInBackground: true },
            Vector2: class { constructor(x, y) { this.x = x; this.y = y; } }
        },
        FairyGUI: {
            Utils: { XML: class { constructor(text) { return parseSimpleXml(text); } } },
            Stage: {}
        },
        FairyEditor: {
            FPackageItemType: { FOLDER: 'folder', IMAGE: 'image', COMPONENT: 'component', SOUND: 'sound', FONT: 'font', MOVIECLIP: 'movieclip' },
            FObjectType: { MOVIECLIP: 'movieclip' },
            FPackageItem: class {},
            CopyHandler: MockCopyHandler,
            DependencyQuery: { SeekLevel: { SELECTION: 0, SAME_PACKAGE_BUT_NOT_EXPORTED: 1, SAME_PACKAGE: 2 } },
            App: {
                project: {
                    id: 'proj01',
                    name: 'MockProject',
                    basePath: 'C:\\MockUI',
                    type: 'Unity',
                    allPackages: list(packages),
                    GetPackage: id => packages.find(p => p.id === id) || null,
                    GetPackageByName: name => packages.find(p => p.name === name) || null,
                    GetItemByURL: url => {
                        for (const p of packages) {
                            for (const it of p._items) {
                                if (it.GetURL() === url) return it;
                            }
                        }
                        return null;
                    },
                    SetChanged() {}
                },
                docView: {
                    FindDocument: url => openDocs.get(url) || null,
                    HasUnsavedDocuments: () => hasUnsavedDocs || Array.from(openDocs.values()).some(d => d.isModified)
                },
                activeDoc: null,
                add_onUpdate() {}
            }
        }
    };

    const ctx = vm.createContext({
        CS,
        exports: {},
        require: id => id === 'puerts' ? { $generic: (ctor) => ctor, $typeof: x => x } : require(id),
        console,
        Date,
        JSON,
        Math,
        Number,
        String,
        Boolean,
        Array,
        Object,
        Set,
        Map,
        RegExp,
        Error
    });
    vm.runInContext(code, ctx);

    const call = (action, params = {}) => ctx.handleCommand({ id: 'req-copy', action, params });
    return {
        ctx, call, sourcePkg, targetPkg, compA, privBg, pubIcon, folderItem, branchItem,
        makeItem, hasFile, openDocs,
        setUnsaved: v => { hasUnsavedDocs = v; },
        setDropTargetXml: v => { dropTargetXmlOnSave = v; },
        setSkipDiskCopy: v => { skipDiskCopy = v; },
        setSimulateSourceDeletionBug: v => { simulateSourceDeletionBug = v; }
    };
}

const tests = [];
const test = (name, fn) => tests.push([name, fn]);

test('cross-package clone defaults to same_package_unexported and preserves source', () => {
    const h = makeHarness();
    const res = h.call('copy_resource', {
        url: h.compA.GetURL(),
        targetPackage: 'TargetPkg',
        targetFolder: '/Cloned/'
    });
    assert.equal(res.operation, 'copied');
    assert.equal(res.mode, 'cross_package');
    assert.equal(res.dependencyMode, 'same_package_unexported');
    assert.equal(res.saved, true);
    assert.equal(res.persisted, true);
    assert.deepEqual(Array.from(res.savedPackages), ['TargetPkg']);
    assert.equal(res.copiedItems.length, 2); // HeroCard + unexported CardBg; exported SharedIcon not copied
    assert.equal(res.created.name, 'HeroCard');
    assert.equal(res.created.path, '/Cloned/');
    assert.notEqual(res.newUrl, res.sourceUrl);
    // Source remains intact and source package not dirtied/re-saved
    assert.ok(h.sourcePkg.GetItem('cmpA'));
    assert.ok(h.sourcePkg.GetItem('imgP'));
    assert.equal(h.hasFile(h.compA.file), true);
    assert.equal(h.sourcePkg.saveCount, 1);
    assert.equal(h.targetPkg.saveCount, 2);
});

test('cross-package clone selection and same_package dependency modes work', () => {
    const h = makeHarness();
    const sel = h.call('copy_resource', {
        url: h.compA.GetURL(),
        targetPackage: 'TargetPkg',
        targetFolder: '/OnlyMain/',
        dependencyMode: 'selection'
    });
    assert.equal(sel.copiedItems.length, 1);

    const all = h.call('copy_resource', {
        url: h.compA.GetURL(),
        targetPackage: 'TargetPkg',
        targetFolder: '/AllDeps/',
        dependencyMode: 'same_package'
    });
    assert.equal(all.copiedItems.length, 3);
});

test('cross-package clone supports targetName, shadow-name avoidance, and exported override', () => {
    const h = makeHarness();
    // Pre-place an existing unrelated HeroCard in TargetPkg/Cloned/
    const existing = h.makeItem(h.targetPkg, { id: 'exist1', name: 'HeroCard', fileName: 'HeroCard.xml', type: 'component', path: '/Cloned/' });
    h.targetPkg._items.push(existing);
    h.targetPkg.Save();

    const res = h.call('copy_resource', {
        url: h.compA.GetURL(),
        targetPackage: 'TargetPkg',
        targetFolder: '/Cloned/',
        targetName: 'EventHeroCard',
        dependencyMode: 'selection',
        exported: false
    });
    assert.equal(res.operation, 'copied');
    assert.equal(res.created.name, 'EventHeroCard');
    assert.equal(res.created.exported, false);
    assert.equal(res.autoRenamed, false);
    // Existing HeroCard must remain untouched
    assert.equal(h.targetPkg.GetItem('exist1').name, 'HeroCard');
    assert.ok(h.targetPkg._items.some(i => i.name === 'EventHeroCard' && i.exported === false));
});

test('cross-package conflict policies: error, skip, auto_rename, replace, and custom targetName replace rejection', () => {
    const h = makeHarness();
    h.call('copy_resource', {
        url: h.compA.GetURL(),
        targetPackage: 'TargetPkg',
        targetFolder: '/Conf/',
        dependencyMode: 'selection'
    });

    assert.throws(() => h.call('copy_resource', {
        url: h.compA.GetURL(),
        targetPackage: 'TargetPkg',
        targetFolder: '/Conf/',
        dependencyMode: 'selection',
        conflictPolicy: 'error'
    }), e => e.code === 'resource_conflict');

    const skipped = h.call('copy_resource', {
        url: h.compA.GetURL(),
        targetPackage: 'TargetPkg',
        targetFolder: '/Conf/',
        dependencyMode: 'selection',
        conflictPolicy: 'skip'
    });
    assert.equal(skipped.operation, 'skipped');
    assert.equal(skipped.skipped, true);
    assert.equal(skipped.diskWrite, false);

    const renamed = h.call('copy_resource', {
        url: h.compA.GetURL(),
        targetPackage: 'TargetPkg',
        targetFolder: '/Conf/',
        dependencyMode: 'selection',
        conflictPolicy: 'auto_rename'
    });
    assert.equal(renamed.operation, 'copied');
    assert.equal(renamed.autoRenamed, true);
    assert.equal(renamed.created.name, 'HeroCard(1)');

    const replaced = h.call('copy_resource', {
        url: h.compA.GetURL(),
        targetPackage: 'TargetPkg',
        targetFolder: '/Conf/',
        dependencyMode: 'selection',
        conflictPolicy: 'replace'
    });
    assert.equal(replaced.operation, 'copied');
    assert.equal(replaced.created.name, 'HeroCard');

    assert.throws(() => h.call('copy_resource', {
        url: h.compA.GetURL(),
        targetPackage: 'TargetPkg',
        targetFolder: '/Conf/',
        targetName: 'HeroCardCopy',
        dependencyMode: 'selection',
        conflictPolicy: 'replace'
    }), /不支持 conflictPolicy=replace/);
});

test('same-package clone supports same-folder auto_rename, cross-folder same-name, skip, and rejects replace', () => {
    const h = makeHarness();
    // Same folder conflict -> error by default
    assert.throws(() => h.call('copy_resource', {
        url: h.compA.GetURL()
    }), e => e.code === 'resource_conflict');

    // Same folder skip
    const skipped = h.call('copy_resource', {
        url: h.compA.GetURL(),
        conflictPolicy: 'skip'
    });
    assert.equal(skipped.operation, 'skipped');

    // Same folder auto_rename
    const autoRenamed = h.call('copy_resource', {
        url: h.compA.GetURL(),
        conflictPolicy: 'auto_rename'
    });
    assert.equal(autoRenamed.operation, 'copied');
    assert.equal(autoRenamed.mode, 'same_package');
    assert.equal(autoRenamed.created.name, 'HeroCard_1');
    assert.equal(autoRenamed.created.path, '/Cards/');

    // Different folder keeping exact same name (temp name -> move -> rename)
    const movedCopy = h.call('copy_resource', {
        url: h.compA.GetURL(),
        targetFolder: '/CardsBackup/',
        exported: false
    });
    assert.equal(movedCopy.operation, 'copied');
    assert.equal(movedCopy.created.name, 'HeroCard');
    assert.equal(movedCopy.created.path, '/CardsBackup/');
    assert.equal(movedCopy.created.exported, false);
    assert.ok(h.sourcePkg.GetItem('cmpA'));

    // Missing folder rejected when createFolders=false
    assert.throws(() => h.call('copy_resource', {
        url: h.compA.GetURL(),
        targetFolder: '/NoSuchDir/',
        createFolders: false
    }), e => e.code === 'folder_not_found');

    // Same-package replace rejected
    assert.throws(() => h.call('copy_resource', {
        url: h.compA.GetURL(),
        targetFolder: '/CardsBackup/',
        conflictPolicy: 'replace'
    }), /同包克隆不支持 conflictPolicy=replace/);
});

test('guards reject dirty docs, folders, branch items, publish-in-progress, and persistence failure', () => {
    const h = makeHarness();
    assert.throws(() => h.call('copy_resource', { url: h.folderItem.GetURL(), targetPackage: 'TargetPkg' }), e => e.code === 'unsupported_resource_type');
    assert.throws(() => h.call('copy_resource', { url: h.branchItem.GetURL(), targetPackage: 'TargetPkg' }), e => e.code === 'unsupported_resource_type');

    h.setUnsaved(true);
    assert.throws(() => h.call('copy_resource', { url: h.compA.GetURL(), targetPackage: 'TargetPkg' }), e => e.code === 'document_dirty');
    h.setUnsaved(false);

    vm.runInContext('publishInProgress = true;', h.ctx);
    assert.throws(() => h.call('copy_resource', { url: h.compA.GetURL(), targetPackage: 'TargetPkg' }), /发布进行中/);
    vm.runInContext('publishInProgress = false;', h.ctx);

    h.setDropTargetXml(true);
    assert.throws(() => h.call('copy_resource', {
        url: h.compA.GetURL(),
        targetPackage: 'TargetPkg',
        targetFolder: '/MissingXml/',
        dependencyMode: 'selection'
    }), e => e.code === 'persistence_failed');
    h.setDropTargetXml(false);

    const h2 = makeHarness();
    h2.setSimulateSourceDeletionBug(true);
    assert.throws(() => h2.call('copy_resource', {
        url: h2.compA.GetURL(),
        targetPackage: 'TargetPkg',
        targetFolder: '/Bug/',
        dependencyMode: 'selection'
    }), e => e.code === 'persistence_failed');
});

for (const [name, fn] of tests) {
    fn();
    console.log('PASS ' + name);
}
console.log(`${tests.length} resource copy host cases passed`);
