"""Named analysis parameters of passes 4-5. Every run records the values it used (run.json)
and how often each bound was hit."""

import copy

DEFAULTS = {
    # Core services: constant initializer of each global whose name matches this pattern.
    "core_entry_global": r"^CFE_[A-Z0-9_]+_ModuleEntry$",
    # Positions of the fields in Target_ObjectTable_t (the facts give struct fields by position).
    "core_entry_fields": {"Name": 0, "EarlyInit": 1, "TaskMain": 2},
    "core_entry_evidence": "cfe/cmake/target/inc/target_objtab.h:47-55",
    # Start-up order (design.md 3.13): the function of the start-up actor's module that walks the core object table.
    # Its indirect call of the EarlyInit field of the rows names the table (through constant globals); the rows are
    # read from that table's constant initializer, in array order, up to its null row. ES walks the same table for
    # the main tasks (cfe_es_start.c:775-847). None: the order is not read. A cFE that declares its core services
    # in one typed table (core_object_table) gives the order by the row numbers of that table instead.
    "core_start_function": {"function": "CFE_ES_CreateObjects",
                            "evidence": "cfe/modules/es/fsw/src/cfe_es_start.c:751-773,775-847"},
    # Waits with a timeout and the start-up order (design.md 3.13). "none": code after a wait for a system state is
    # placed only after the start of its task; "core": in a core application, code after its wait for a system
    # state is placed after the step that raises that state (assumes the wait ends by reaching the state, not by
    # its timeout); "all": the same for every application whose entry function makes the wait.
    "waits_counted_for_start_order": "none",
    # Core services, second form: one table of typed rows instead of one global per service (a cFE that
    # declares CFE_ES_ObjectTable[]). None: not used. A target that needs it gives the whole description,
    # with the source lines it rests on (target.yaml `analysis_params`):
    #   {"global": NAME, "fields": {"ObjectType": i, "ObjectName": j, "FuncPtrUnion": k},
    #    "core_task_types": [VALUES of ObjectType whose rows are started as core applications],
    #    "evidence": "file:lines",
    #    "function_call_types": [VALUES of ObjectType whose rows' FuncPtrUnion function ES calls directly]}
    # The rows are the array elements of the initializer; runs of zeros are empty rows. The entry function is
    # the function in the FuncPtrUnion field, and the service's module is the module that defines it.
    # function_call_types (optional, design.md 3.13): the one indirect call of the FuncPtrUnion field of the rows
    # calls only the functions of the rows of these types (a switch on ObjectType in the source, which the facts
    # do not show; the source lines go in evidence). Without it that call is taken as a call of every function the
    # facts name for the field, the task entries included.
    "core_object_table": None,
    # Start-up order (design.md 3.13): functions whose indirect call is the start of a task, because it calls the
    # entry function kept in the record of the task that runs it (the entry given to the task creation). A
    # resolved target of an indirect call in one of them is the start of that task; a resolved target elsewhere
    # that names the entry function of a task is a call of that function from other code.
    "task_entry_functions": [
        {"function": "CFE_ES_TaskEntryPoint",
         "evidence": "cfe/modules/es/fsw/src/cfe_es_apps.c:573-601,613-641,664-666"},
        {"function": "OS_TaskEntryPoint", "evidence": "osal/src/os/shared/src/osapi-task.c:78-90,124-134,195-197"},
    ],
    # Platform start-up (design.md 4.1): the functions that the PSP's start-up runs for each module of its base
    # module list, read from the compiled list. The default is the cFS PSP: OS_Application_Startup calls
    # CFE_PSP_ModuleInit (cfe_psp_start.c:391), which calls CFE_PSP_ModuleInitList for CFE_PSP_BASE_MODULE_LIST;
    # that function reads the Api pointer of each row (field 1 of the row: Name 0, Api 1) and calls the Init
    # slot of the API struct (ModuleType 0, Init 2) of every module whose type is not 0, stopping at a null name
    # (cfe_psp_module.c:94-104, 125). `module_kind` is the kind in modules.json of the modules that hold these
    # functions. None: not used. A target with another PSP gives the whole description. A refusal (a global that
    # is not constant, a list that is not understood, a row that does not fit) is recorded in the configuration
    # problems.
    "psp_base_modules": {
        "global": "CFE_PSP_BASE_MODULE_LIST",
        "startup_function": "OS_Application_Startup",
        "init_function": "CFE_PSP_ModuleInit",
        "dispatch_function": "CFE_PSP_ModuleInitList",
        "module_kind": "psp",
        "row_fields": {"Name": 0, "Api": 1},
        "api_fields": {"ModuleType": 0, "Init": 2},
        "evidence": "psp/fsw/pc-linux/src/cfe_psp_start.c:391,449; psp/fsw/shared/src/cfe_psp_module.c:94-104,125",
    },
    # Startup script: an entry-point field with this text means "no initialisation function" for a library
    # (CFE_ES_LoadModule does not look the symbol up and CFE_ES_LoadLibrary calls nothing).
    "startup_no_entry_symbol": "NULL",
    "startup_no_entry_evidence": "cfe/modules/es/fsw/src/cfe_es_apps.c:519-520,1017-1022",
    # Table images: the global that CFE_TBL_FILEDEF defines, and the positions of its fields.
    "table_filedef_global": "CFE_TBL_FileDef",
    "table_filedef_fields": {"ObjectName": 0, "TableName": 1, "Description": 2, "TgtFilename": 3, "ObjectSize": 4},
    "table_filedef_evidence": "cfe/modules/core_api/fsw/inc/cfe_tbl_filedef.h:58-113,149-150",
    # Out arguments (model 'what') that point to the contents of the resource of the call's key.
    "content_out_whats": ["table_address"],
    # Arguments (model 'what') that name the file a table is loaded from; when several images share a
    # table name, the image whose TgtFilename is the loaded file is the default one.
    "load_source_whats": ["source"],
    # Arguments (model 'what') that say where a load takes the table contents from; the model gives the value
    # that means "from an address" (`values: {address: n}`). A load of a table from an address is recorded as
    # evidence on the events whose key was read from that table's default image (other_load_paths); it is not
    # a key alternative (table contents are the default image, design.md 5).
    "load_source_type_whats": ["source_type"],
    # Roles of modules whose functions are followed when an execution context calls them.
    "follow_module_roles": ["lib", "core-lib", "support"],
    # Follow indirect calls whose targets the extractor resolved (design.md 4: they are not followed).
    "follow_resolved_indirect_calls": False,
    # Bound on the alternatives of one key (phi, snprintf products, arithmetic).
    "max_alts": 64,
    # Bound on nested resolution steps across calls (parameters to their callers, handles to the calls that
    # produced them, locations to their bind calls, table contents to the table's key).
    "max_depth": 12,
    # Alternatives with value 0 or "" (zero initializers, cleared buffers) are not keys of a resource.
    "drop_zero_alternatives": True,
    # Writers that the extractor marks scope maybe_enclosing (an API out argument or an escaping address that
    # is the folded address of the first member of an enclosing object; its extent is unknown) are dropped
    # from a read that an API call wrote exactly through an out argument ("drop_when_exact_api_out"), or
    # kept ("keep"). Every drop is counted (run.json stats.weak_sources_dropped).
    "weak_sources": "drop_when_exact_api_out",
    # Guards (design.md 3.10). A location that a configuration value is copied into also has its initial zero
    # (zero initializer, memset to zero). "drop_when_copy_proven": the zero is left out of the verdict only when
    # a copying store is proven to run for the row that is read (the extractor's "sure" and the store's own
    # guards under the same row); "keep": the zero is always a possible value; "drop_when_config_source": the
    # zero is left out whenever a copy exists (no proof; the first version of the rule). Kept and dropped zeros
    # are counted (run.json activity.initial_zero_sources_kept / _dropped).
    "guard_initial_zero": "drop_when_copy_proven",
    # Guards in the callers: how many call levels above the function of an API call are looked at.
    "caller_guard_depth": 3,
    # Bound on the row assignments tried for one call when the key and a guard use the same index variable.
    "max_rows": 256,
    # Values of each guard operand and run-time writers listed in an event (the totals are recorded).
    "guard_values_shown": 8,
    "guard_writers_shown": 16,
}


def make(override=None):
    p = copy.deepcopy(DEFAULTS)
    for k, v in (override or {}).items():
        if k not in p:
            from .util import ResdepError
            raise ResdepError(f"unknown parameter {k!r} (known: {', '.join(sorted(p))})")
        p[k] = v
    return p
