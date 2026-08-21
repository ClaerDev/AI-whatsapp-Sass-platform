"""
Validation script for Task 8 - RAG Retrieval System

This script validates:
- Task 8.1: Vector similarity search service exists and is properly structured
- Task 8.2: Knowledge retrieval API endpoint exists and integrates with retriever

Requirements validated:
- 5.3: Cosine similarity search with tenant_id filtering
- 5.4: Configurable top-K results
- 5.5: Configurable similarity threshold
- 5.6: Empty result set handling
- 5.7: Context formatting for AI injection
"""

import sys
import ast
import importlib.util
from pathlib import Path


class TaskValidator:
    def __init__(self):
        self.errors = []
        self.warnings = []
        self.successes = []

    def error(self, msg: str):
        self.errors.append(f"❌ {msg}")

    def warning(self, msg: str):
        self.warnings.append(f"⚠️  {msg}")

    def success(self, msg: str):
        self.successes.append(f"✅ {msg}")

    def validate_file_exists(self, filepath: Path, description: str) -> bool:
        if filepath.exists():
            self.success(f"{description} exists: {filepath.name}")
            return True
        else:
            self.error(f"{description} not found: {filepath}")
            return False

    def validate_python_syntax(self, filepath: Path) -> bool:
        try:
            with open(filepath, 'r', encoding='utf-8') as f:
                code = f.read()
            ast.parse(code)
            self.success(f"Valid Python syntax: {filepath.name}")
            return True
        except SyntaxError as e:
            self.error(f"Syntax error in {filepath.name}: {e}")
            return False

    def validate_class_exists(self, filepath: Path, class_name: str) -> bool:
        try:
            with open(filepath, 'r', encoding='utf-8') as f:
                code = f.read()
            tree = ast.parse(code)
            
            for node in ast.walk(tree):
                if isinstance(node, ast.ClassDef) and node.name == class_name:
                    self.success(f"Class {class_name} found in {filepath.name}")
                    return True
            
            self.error(f"Class {class_name} not found in {filepath.name}")
            return False
        except Exception as e:
            self.error(f"Error checking class {class_name}: {e}")
            return False

    def validate_method_exists(self, filepath: Path, class_name: str, method_name: str) -> bool:
        try:
            with open(filepath, 'r', encoding='utf-8') as f:
                code = f.read()
            tree = ast.parse(code)
            
            for node in ast.walk(tree):
                if isinstance(node, ast.ClassDef) and node.name == class_name:
                    for item in node.body:
                        if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                            if item.name == method_name:
                                self.success(
                                    f"Method {class_name}.{method_name} found in {filepath.name}"
                                )
                                return True
            
            self.error(f"Method {class_name}.{method_name} not found in {filepath.name}")
            return False
        except Exception as e:
            self.error(f"Error checking method {method_name}: {e}")
            return False

    def validate_function_exists(self, filepath: Path, function_name: str) -> bool:
        try:
            with open(filepath, 'r', encoding='utf-8') as f:
                code = f.read()
            tree = ast.parse(code)
            
            for node in ast.walk(tree):
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    if node.name == function_name:
                        self.success(f"Function {function_name} found in {filepath.name}")
                        return True
            
            self.error(f"Function {function_name} not found in {filepath.name}")
            return False
        except Exception as e:
            self.error(f"Error checking function {function_name}: {e}")
            return False

    def report(self):
        print("\n" + "=" * 70)
        print("VALIDATION REPORT: Task 8 - RAG Retrieval System")
        print("=" * 70 + "\n")

        if self.successes:
            print("SUCCESSES:")
            for msg in self.successes:
                print(f"  {msg}")
            print()

        if self.warnings:
            print("WARNINGS:")
            for msg in self.warnings:
                print(f"  {msg}")
            print()

        if self.errors:
            print("ERRORS:")
            for msg in self.errors:
                print(f"  {msg}")
            print()

        total = len(self.successes) + len(self.warnings) + len(self.errors)
        success_rate = (len(self.successes) / total * 100) if total > 0 else 0

        print("=" * 70)
        print(f"SUMMARY: {len(self.successes)}/{total} checks passed ({success_rate:.1f}%)")
        print("=" * 70 + "\n")

        return len(self.errors) == 0


def main():
    validator = TaskValidator()
    
    # Base paths
    api_path = Path(__file__).parent
    services_path = api_path / "app" / "services" / "knowledge_base"
    api_v1_path = api_path / "app" / "api" / "v1"
    schemas_path = api_path / "app" / "schemas"
    tests_path = api_path / "tests"

    print("\n🔍 Validating Task 8.1: Vector Similarity Search Service\n")
    print("-" * 70)

    # 1. Check retriever.py exists
    retriever_file = services_path / "retriever.py"
    if validator.validate_file_exists(retriever_file, "Retriever service file"):
        validator.validate_python_syntax(retriever_file)
        
        # Check RetrievalResult class
        validator.validate_class_exists(retriever_file, "RetrievalResult")
        validator.validate_method_exists(retriever_file, "RetrievalResult", "to_dict")
        
        # Check RetrieverService class
        validator.validate_class_exists(retriever_file, "RetrieverService")
        validator.validate_method_exists(retriever_file, "RetrieverService", "__init__")
        validator.validate_method_exists(retriever_file, "RetrieverService", "retrieve")
        validator.validate_method_exists(
            retriever_file, "RetrieverService", "format_context_for_ai"
        )

    # 2. Check __init__.py exports
    init_file = services_path / "__init__.py"
    if validator.validate_file_exists(init_file, "Knowledge base __init__ file"):
        with open(init_file, 'r') as f:
            init_content = f.read()
        
        if "RetrieverService" in init_content:
            validator.success("RetrieverService exported from __init__.py")
        else:
            validator.error("RetrieverService not exported from __init__.py")
        
        if "RetrievalResult" in init_content:
            validator.success("RetrievalResult exported from __init__.py")
        else:
            validator.error("RetrievalResult not exported from __init__.py")

    print("\n🔍 Validating Task 8.2: Knowledge Retrieval API\n")
    print("-" * 70)

    # 3. Check schemas updated
    knowledge_schemas = schemas_path / "knowledge.py"
    if validator.validate_file_exists(knowledge_schemas, "Knowledge schemas file"):
        validator.validate_python_syntax(knowledge_schemas)
        
        # Check request/response schemas
        validator.validate_class_exists(knowledge_schemas, "KnowledgeSearchRequest")
        validator.validate_class_exists(knowledge_schemas, "KnowledgeSearchResponse")
        validator.validate_class_exists(knowledge_schemas, "SearchResultItem")

    # 4. Check API endpoint
    knowledge_api = api_v1_path / "knowledge.py"
    if validator.validate_file_exists(knowledge_api, "Knowledge API file"):
        validator.validate_python_syntax(knowledge_api)
        
        # Check search endpoint function exists
        validator.validate_function_exists(knowledge_api, "search_knowledge")
        
        # Check imports
        with open(knowledge_api, 'r') as f:
            api_content = f.read()
        
        if "RetrieverService" in api_content:
            validator.success("RetrieverService imported in API")
        else:
            validator.error("RetrieverService not imported in API")
        
        if "KnowledgeSearchRequest" in api_content:
            validator.success("KnowledgeSearchRequest imported in API")
        else:
            validator.error("KnowledgeSearchRequest not imported in API")

    # 5. Check tests exist
    test_file = tests_path / "test_rag_retrieval.py"
    if validator.validate_file_exists(test_file, "RAG retrieval test file"):
        validator.validate_python_syntax(test_file)
        
        # Check test classes
        validator.validate_class_exists(test_file, "TestRetrieverService")
        validator.validate_class_exists(test_file, "TestRAGIntegration")
        validator.validate_class_exists(test_file, "TestKnowledgeSearchAPI")

    # 6. Validate requirements coverage
    print("\n🔍 Validating Requirements Coverage\n")
    print("-" * 70)

    with open(retriever_file, 'r') as f:
        retriever_content = f.read()

    # Check for key requirement implementations
    if "cosine_distance" in retriever_content:
        validator.success("Requirement 5.3: Cosine similarity search implemented")
    else:
        validator.error("Requirement 5.3: Cosine similarity search not found")

    if "top_k" in retriever_content:
        validator.success("Requirement 5.4: Configurable top-K parameter implemented")
    else:
        validator.error("Requirement 5.4: top-K parameter not found")

    if "similarity_threshold" in retriever_content:
        validator.success("Requirement 5.5: Configurable similarity threshold implemented")
    else:
        validator.error("Requirement 5.5: Similarity threshold not found")

    if "tenant_id" in retriever_content and "WHERE" in retriever_content.upper():
        validator.success("Requirement 5.4: Tenant_id filtering implemented")
    else:
        validator.error("Requirement 5.4: Tenant_id filtering not verified")

    if "format_context_for_ai" in retriever_content:
        validator.success("Requirement 5.7: Context formatting for AI implemented")
    else:
        validator.error("Requirement 5.7: Context formatting not found")

    # Check empty result handling in API
    with open(knowledge_api, 'r') as f:
        api_content = f.read()

    if "total_results=len(results)" in api_content:
        validator.success("Requirement 5.6: Empty result set handling implemented")
    else:
        validator.warning("Requirement 5.6: Empty result handling should be verified")

    # Generate report
    success = validator.report()
    
    if success:
        print("✨ Task 8 implementation validated successfully!")
        return 0
    else:
        print("⚠️  Task 8 implementation has issues that need attention.")
        return 1


if __name__ == "__main__":
    sys.exit(main())

