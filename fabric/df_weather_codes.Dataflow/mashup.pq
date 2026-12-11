[StagingDefinition = [Kind = "FastCopy"]]
section Section1;
[DataDestinations = {[Definition = [Kind = "Reference", QueryName = "weather_code_DataDestination", IsNewTarget = false], Settings = [Kind = "Manual", AllowCreation = false, ColumnSettings = [Mappings = {[SourceColumnName = "weather_code", DestinationColumnName = "weather_code"], [SourceColumnName = "description", DestinationColumnName = "description"], [SourceColumnName = "category", DestinationColumnName = "category"]}], DynamicSchema = false, UpdateMethod = [Kind = "Replace"], TypeSettings = [Kind = "Table"]]]}]
shared weather_code = let Source = Lakehouse.Contents([HierarchicalNavigation = null, EnableVorder = true, OutputMetadataRefresh = true]), #"Navigation 1" = Source{[workspaceId = "."]}[Data], #"Navigation 2" = #"Navigation 1"{[lakehouseName = "lh_bronze"]}[Data], #"Navigation 3" = #"Navigation 2"{[Id = "Files", ItemKind = "Folder"]}[Data], #"Navigation 4" = #"Navigation 3"{[Name = "seed"]}[Content], #"Navigation 5" = #"Navigation 4"{[Name = "wmo_weather_codes.csv"]}[Content], #"Imported CSV" = Csv.Document(#"Navigation 5", [Delimiter = ",", Columns = 3, Encoding = 65001, QuoteStyle = QuoteStyle.Csv]), #"Promoted headers" = Table.PromoteHeaders(#"Imported CSV", [PromoteAllScalars = true]), #"Trimmed text" = Table.TransformColumns(#"Promoted headers", {{"weather_code", Text.Trim, type text}, {"description", Text.Trim, type text}, {"category", Text.Trim, type text}}), #"Changed column type" = Table.TransformColumnTypes(#"Trimmed text", {{"weather_code", Int64.Type}, {"description", type text}, {"category", type text}}) in #"Changed column type";
shared weather_code_DataDestination = let
  Pattern = Fabric.Warehouse([HierarchicalNavigation = true, CreateNavigationProperties = false]),
  Navigation_1 = Pattern{[workspaceId = "."]}[Data],
  Navigation_2 = Navigation_1{[displayName = "wh_gold"]}[Data],
  Navigation_3 = Navigation_2{[Schema = "dim"]}[Data],
  TableNavigation = Navigation_3{[Name = "weather_code"]}[Data]
in
  TableNavigation;
