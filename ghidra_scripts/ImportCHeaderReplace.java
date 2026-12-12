// Imports a C header's data types into the current program, REPLACING
// same-named existing types in place — no duplicated types under a
// file-named category, no manual merge.
//
// Why: File > Parse C Source categorises each header's types by the
// source filename ("Player.h/Player"), so it never collides with your
// existing "Player" — you just get a second copy to hand-merge, and
// paste/drag-and-drop merges in the Data Type Manager are unreliable
// (upstream issue #4634).
//
// How: parse directly into the program manager (its language/compiler
// gives 4-byte pointers for PowerPC:BE:32:Gekko_Broadway), then move the
// freshly parsed types out of the file-named category to root (or to
// DEST_PREFIX) and resolve() each with REPLACE_EXISTING. resolve()
// matches by category path, so "/Player" replaces your existing Player
// in place — applied locations keep pointing at it. Genuinely new
// types are added at root. Run again after each mem_struct export and
// the types just update.
//
// Usage: Script Manager > ImportCHeaderReplace > Run. Leave
// HEADER_PATH blank to be prompted for the .h exported from mem_struct
// (File > Export C Header...), e.g. data/Player.h. Set DEST_PREFIX to
// e.g. "/mem1_midgame.raw" to land types in that category instead of
// root (replaces "$DEST_PREFIX/Player").
//
// @category Data Types
// @runtime Java

import java.io.File;
import java.util.ArrayList;
import java.util.List;

import ghidra.app.script.GhidraScript;
import ghidra.app.util.cparser.C.CParserUtils.CParseResults;
import ghidra.app.services.DataTypeManagerService;
import ghidra.app.util.cparser.C.CParserUtils;
import ghidra.program.model.data.CategoryPath;
import ghidra.program.model.data.DataType;
import ghidra.program.model.data.DataTypeConflictHandler;
import ghidra.program.model.data.DataTypeManager;
import ghidra.util.task.TaskMonitor;

public class ImportCHeaderReplace extends GhidraScript {

	// Default header to import; leave blank to be prompted.
	private static final String HEADER_PATH = "";

	// Category in the program to land types under, e.g.
	// "/mem1_midgame.raw". Blank = root ("/Player").
	private static final String DEST_PREFIX = "";

	@Override
	protected void run() throws Exception {
		String path = HEADER_PATH;
		if (path == null || path.isBlank()) {
			path = askFile("Select C header to import (replaces same-named types in place)",
				"Import").getAbsolutePath();
		}
		File header = new File(path);
		if (!header.isFile()) {
			println("ImportCHeaderReplace: no such file: " + path);
			return;
		}

		DataTypeManagerService service =
			state.getTool().getService(DataTypeManagerService.class);
		DataTypeManager[] open = service != null ? service.getDataTypeManagers()
				: new DataTypeManager[] { currentProgram.getDataTypeManager() };
		DataTypeManager progMgr = currentProgram.getDataTypeManager();

		CategoryPath destRoot = (DEST_PREFIX == null || DEST_PREFIX.isBlank()) ? CategoryPath.ROOT
				: new CategoryPath(CategoryPath.ROOT, DEST_PREFIX.replaceFirst("^/", ""));

		// Snapshot existing type paths so we can tell what the parse added.
		List<DataType> before = new ArrayList<>();
		progMgr.getAllDataTypes(before);
		java.util.Set<String> beforePaths = new java.util.HashSet<>();
		for (DataType dt : before) {
			beforePaths.add(dt.getPathName());
		}

		int tx = currentProgram.startTransaction("Import " + header.getName());
		try {
			// Parse into the program manager itself: the program's
			// language/compiler determines sizes (pointer = 4 here).
			CParseResults results = CParserUtils.parseHeaderFiles(open,
				new String[] { header.getAbsolutePath() }, null, new String[0], progMgr,
				TaskMonitor.DUMMY);
			if (results != null && !results.successful()) {
				println("ImportCHeaderReplace: parse problems:\n" + results.getFormattedParseMessage(null));
			}

			List<DataType> after = new ArrayList<>();
			progMgr.getAllDataTypes(after);
			DataTypeConflictHandler replace =
				DataTypeConflictHandler.ConflictResolutionPolicy.REPLACE_EXISTING.getHandler();

			for (DataType dt : after) {
				if (beforePaths.contains(dt.getPathName())) {
					continue; // pre-existing type, untouched by the parse
				}
				if (dt.isPointer() || dt.isArray()) {
					continue; // wrappers resolve with their base types
				}
				// Move out of the file-named category to the destination,
				// then replace-in-place (or add if new). The parsed copy is
				// discarded by resolve() when it replaces.
				DataType copy = dt.copy(progMgr);
				copy.setCategoryPath(destRoot);
				DataType resolved = progMgr.resolve(copy, replace);
				println("Imported: " + dt.getPathName() + " -> " + resolved.getPathName()
					+ " (" + resolved.getLength() + " bytes)");
				progMgr.remove(dt);
			}
		}
		finally {
			currentProgram.endTransaction(tx, true);
		}
		println("ImportCHeaderReplace: done importing " + path);
	}
}
