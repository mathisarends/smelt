# fastapi/redundant-router-name

[Full rule and examples](../../integrations/fastapi/redundant-router-name.md)

## How to fix

Rename the router and update references, imports and exports. Where one module needs several routers, keep one router per module, such as routers/changes.py and routers/files.py, import these modules and use changes.router and files.router instead of aliases. If the old name says more than the module path, move that to the file name. Importing the router directly from its module avoids a re-export named router in a package initializer, which would hide a submodule of the same name. No automatic rename is performed. Enable rules: {fastapi/redundant-router-name: error}.
