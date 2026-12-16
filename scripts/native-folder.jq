# Read a snapshot of Xochitl's metadata, never its current web selection.
def uuid: type == "string" and test("^[a-f0-9]{8}(-[a-f0-9]{4}){3}-[a-f0-9]{12}$");
def folder: .type == "CollectionType" and (.deleted == null or .deleted == false);

(reduce inputs as $doc ({};
    (input_filename | split("/")[-1] | rtrimstr(".metadata")) as $id |
    if has($id) or ($doc | type != "object") then error("invalid metadata")
    else .[$id] = $doc end
)) as $index |
if ($index | length) != $count then error("incomplete metadata")
elif $destination | uuid then
    # A subfolder of a trashed folder is also in Trash. Detect loops as well.
    def active($seen):
        . as $id |
        if . == "" then true
        elif uuid and ($seen | has($id) | not) and ($index[$id] | folder)
        then $index[$id].parent | active($seen + {($id): true})
        else error("invalid or unavailable folder") end;
    $destination | select(active({}))
else
    reduce ($destination | split("/")[]) as $name ("";
        . as $parent |
        if . == "missing" then .
        else
            [$index | to_entries[] | select(.value.parent == $parent and
                                            .value.visibleName == $name)] as $matches |
            if ($matches | length) == 0 then "missing"
            elif ($matches | length) == 1 and ($matches[0].value | folder)
                 and ($matches[0].key | uuid) then $matches[0].key
            else error("ambiguous or invalid folder") end
        end)
end
