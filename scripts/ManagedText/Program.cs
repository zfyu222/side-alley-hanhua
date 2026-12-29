using System.Text.Json;
using Mono.Cecil;
using Mono.Cecil.Cil;

if ((args.Length == 4 || args.Length == 5) && args[0] == "patch")
{
    Patch(args[1], args[2], args[3], args.Length == 5 ? args[4] : null);
    return;
}
if (args.Length != 2)
    throw new ArgumentException("Expected input DLL and extraction JSON, or patch input DLL edits JSON output DLL.");
var assembly = AssemblyDefinition.ReadAssembly(args[0]);
var calls = new List<object>();
var literals = new List<object>();
foreach (var type in AllTypes(assembly.MainModule.Types))
{
    foreach (var method in type.Methods.Where(item => item.HasBody))
    {
        var instructions = method.Body.Instructions;
        var predecessors = instructions.ToDictionary(item => item, _ => new List<Instruction>());
        foreach (var item in instructions)
        {
            var flow = item.OpCode.FlowControl;
            if (item.Next != null && flow is not (FlowControl.Branch or FlowControl.Return or FlowControl.Throw))
                predecessors[item.Next].Add(item);
            if (item.Operand is Instruction target)
                predecessors[target].Add(item);
            if (item.Operand is Instruction[] targets)
                foreach (var branchTarget in targets) predecessors[branchTarget].Add(item);
        }
        foreach (var item in instructions)
        {
            var location = $"Managed/Assembly-CSharp.dll#{method.MetadataToken.ToUInt32():x8}/{item.Offset:x4}";
            if (item.OpCode.Code == Code.Ldstr)
                literals.Add(new { location, type = type.FullName, method = method.Name, source = (string)item.Operand });

            if (item.Operand is not MethodReference called || item.OpCode.Code is not (Code.Call or Code.Callvirt))
                continue;
            if (called.DeclaringType.Name != "GameManager" && called.Name is not
                ("set_text" or "SetText" or "Append" or "StartCoroutine"))
                continue;

            var values = called.Parameters.Select((parameter, index) => parameter.ParameterType.MetadataType switch
            {
                MetadataType.String or MetadataType.Int32 or MetadataType.Int64 =>
                    Producers(predecessors, item, called.Parameters.Count - index - 1)
                    .Select(producer => new { offset = producer.Offset, value = Constant(producer) }).ToArray(),
                _ => null,
            }).ToArray();
            calls.Add(new { location, type = type.FullName, method = method.Name, target = called.Name, values });
        }
    }
}
var options = new JsonSerializerOptions { WriteIndented = true };
File.WriteAllText(args[1], JsonSerializer.Serialize(new { calls, literals }, options));

static IEnumerable<TypeDefinition> AllTypes(IEnumerable<TypeDefinition> types)
{
    foreach (var type in types)
    {
        yield return type;
        foreach (var nested in AllTypes(type.NestedTypes)) yield return nested;
    }
}

static IEnumerable<Instruction> Producers(
    Dictionary<Instruction, List<Instruction>> predecessors, Instruction call, int depth)
{
    var pending = new Stack<(Instruction, int)>();
    var visited = new HashSet<(Instruction, int)>();
    var sources = new HashSet<Instruction>();
    foreach (var item in predecessors[call]) pending.Push((item, depth));
    while (pending.TryPop(out var state))
    {
        var (item, position) = state;
        if (!visited.Add(state) || position > 64) continue;
        var push = StackSize(item, item.OpCode.StackBehaviourPush);
        var pop = StackSize(item, item.OpCode.StackBehaviourPop);
        if (pop < 0) continue;
        var identity = item.OpCode.Code is Code.Dup or Code.Conv_I8;
        if (position < push && !identity)
        {
            sources.Add(item);
            continue;
        }
        var nextPosition = position < push ? 0 : position - push + pop;
        foreach (var previous in predecessors[item]) pending.Push((previous, nextPosition));
    }
    return sources.OrderBy(item => item.Offset);
}

static int StackSize(Instruction item, StackBehaviour behavior)
{
    return behavior switch
    {
        StackBehaviour.Pop0 or StackBehaviour.Push0 => 0,
        StackBehaviour.PopAll => -1,
        StackBehaviour.Varpop when item.Operand is MethodReference method =>
            method.Parameters.Count + (method.HasThis && item.OpCode.Code != Code.Newobj ? 1 : 0),
        StackBehaviour.Varpush when item.Operand is MethodReference method =>
            method.ReturnType.MetadataType == MetadataType.Void ? 0 : 1,
        StackBehaviour.Varpop or StackBehaviour.Varpush => -1,
        _ => behavior.ToString().Count(character => character == '_') + 1,
    };
}

static object? Constant(Instruction item) => item.OpCode.Code switch
{
    Code.Ldstr or Code.Ldc_I4 or Code.Ldc_I4_S or Code.Ldc_I8 => item.Operand,
    >= Code.Ldc_I4_M1 and <= Code.Ldc_I4_8 => item.OpCode.Code - Code.Ldc_I4_0,
    _ => null,
};



static void Patch(string input, string editsPath, string output, string? supportPath)
{
    if (File.Exists(output))
        throw new IOException($"Output already exists: {output}");
    var edits = JsonSerializer.Deserialize<Edit[]>(File.ReadAllText(editsPath))
        ?? throw new InvalidDataException("Missing edits");
    if (edits.Length == 0)
        throw new InvalidDataException("Empty patch");
    using var module = dnlib.DotNet.ModuleDefMD.Load(input);
    var seen = new HashSet<(uint, uint)>();
    var changes = new List<(dnlib.DotNet.MethodDef Method, int Index, Edit Replacement)>();
    foreach (var edit in edits)
    {
        var token = Convert.ToUInt32(edit.Token, 16);
        var offset = Convert.ToUInt32(edit.Offset, 16);
        if (!seen.Add((token, offset)) || string.IsNullOrWhiteSpace(edit.Translation))
            throw new InvalidDataException($"Duplicate location or empty translation: {edit.Token}/{edit.Offset}");
        if (module.ResolveToken(token) is not dnlib.DotNet.MethodDef { HasBody: true } method)
            throw new InvalidDataException($"Missing method: {edit.Token}");
        var item = method.Body.Instructions.SingleOrDefault(instruction => instruction.Offset == offset);
        if (item?.OpCode.Code != dnlib.DotNet.Emit.Code.Ldstr || (string)item.Operand != edit.Source)
            throw new InvalidDataException($"Original text mismatch: {edit.Token}/{edit.Offset}");
        changes.Add((method, method.Body.Instructions.IndexOf(item), edit));
    }
    foreach (var change in changes)
        change.Method.Body.Instructions[change.Index].Operand = change.Replacement.Translation;

    using var support = supportPath is null ? null : dnlib.DotNet.ModuleDefMD.Load(supportPath);
    var start = support is null ? null : InstallFontSupport(module, support);
    var options = new dnlib.DotNet.Writer.ModuleWriterOptions(module);
    options.MetadataOptions.Flags |= dnlib.DotNet.Writer.MetadataFlags.PreserveAll;
    var temporary = output + ".tmp";
    try
    {
        module.Write(temporary, options);
        using var verification = dnlib.DotNet.ModuleDefMD.Load(File.ReadAllBytes(temporary));
        foreach (var change in changes)
        {
            var method = (dnlib.DotNet.MethodDef)verification.ResolveToken(change.Method.MDToken.Raw);
            var item = method.Body.Instructions[change.Index + (change.Method == start ? 1 : 0)];
            if (item.OpCode.Code != dnlib.DotNet.Emit.Code.Ldstr ||
                item.Operand as string != change.Replacement.Translation)
                throw new InvalidDataException($"Re-read failed: {change.Replacement.Token}/{change.Replacement.Offset}");
        }
        File.Move(temporary, output);
    }
    finally
    {
        File.Delete(temporary);
    }
    Console.WriteLine($"Verified {edits.Length} managed occurrences");
}

static dnlib.DotNet.MethodDef InstallFontSupport(dnlib.DotNet.ModuleDef module, dnlib.DotNet.ModuleDef support)
{
    var helper = support.Types.Single(type => type.FullName == "SideAlleyChinese.FontSupport");
    var manager = module.Types.Single(type => type.Name == "GameManager");
    var start = manager.Methods.Single(method => method.Name == "Start");
    var print = manager.NestedTypes.Single(type => type.Name.String.StartsWith("<printText>d__"));
    var move = print.Methods.Single(method => method.Name == "MoveNext");
    var importer = new dnlib.DotNet.Importer(module);
    foreach (string name in new[] { "Split", "Join" })
    {
        var item = move.Body.Instructions.Single(instruction =>
            instruction.Operand is dnlib.DotNet.IMethod called &&
            called.DeclaringType.FullName == "System.String" && called.Name == name);
        item.OpCode = dnlib.DotNet.Emit.OpCodes.Call;
        item.Operand = importer.Import(helper.Methods.Single(method => method.Name == name));
    }
    var slowPrint = manager.Methods.Single(method => method.Name == "slowPrint");
    var startCoroutine = slowPrint.Body.Instructions.Single(instruction =>
        instruction.Operand is dnlib.DotNet.IMethod called && called.Name == "StartCoroutine");
    int callIndex = slowPrint.Body.Instructions.IndexOf(startCoroutine);
    var nextInst = slowPrint.Body.Instructions[callIndex + 1];
    if (nextInst.OpCode.Code != dnlib.DotNet.Emit.Code.Pop)
        throw new InvalidDataException("Unexpected slowPrint IL after StartCoroutine");
    slowPrint.Body.Instructions.Insert(callIndex, dnlib.DotNet.Emit.Instruction.Create(dnlib.DotNet.Emit.OpCodes.Ldarg_1));
    startCoroutine.OpCode = dnlib.DotNet.Emit.OpCodes.Call;
    startCoroutine.Operand = importer.Import(helper.Methods.Single(method => method.Name == "StartPrint"));
    slowPrint.Body.Instructions.Remove(nextInst);
    start.Body.Instructions.Insert(0, dnlib.DotNet.Emit.Instruction.Create(dnlib.DotNet.Emit.OpCodes.Call,
        importer.Import(helper.Methods.Single(method => method.Name == "Install"))));
    return start;
}

record Edit(string Token, string Offset, string Source, string Translation);
