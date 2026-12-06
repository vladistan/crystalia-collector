from __future__ import annotations

import re
import sys
from datetime import (
    date,
    datetime,
    time
)
from decimal import Decimal
from enum import Enum
from typing import (
    Any,
    ClassVar,
    Literal,
    Optional,
    Union
)

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    RootModel,
    SerializationInfo,
    SerializerFunctionWrapHandler,
    field_validator,
    model_serializer
)


metamodel_version = "1.12.0"
version = "4.0.0"


class ConfiguredBaseModel(BaseModel):
    model_config = ConfigDict(
        serialize_by_alias = True,
        validate_by_name = True,
        validate_assignment = True,
        validate_default = True,
        extra = "forbid",
        arbitrary_types_allowed = True,
        use_enum_values = True,
        strict = False,
    )





class LinkMLMeta(RootModel[dict[str, Any]]):
    root: dict[str, Any] = {}
    model_config = ConfigDict(frozen=True)

    def __getattr__(self, key:str) -> Any:
        return getattr(self.root, key)

    def __getitem__(self, key:str) -> Any:
        return self.root[key]

    def __setitem__(self, key:str, value: Any) -> None:
        self.root[key] = value

    def __contains__(self, key:str) -> bool:
        return key in self.root


linkml_meta = LinkMLMeta({'classes': {'Catalog': {'class_uri': 'crys:Catalog',
                             'description': 'What a survey wrote: the root items '
                                            'it scanned and everything reached '
                                            'from them. A merged catalog is '
                                            'derived from the catalogs it '
                                            'combines.',
                             'from_schema': 'https://w3id.org/crystalia',
                             'is_a': 'Collection',
                             'name': 'Catalog',
                             'slot_usage': {'conformsTo': {'description': 'The '
                                                                          'version '
                                                                          'of the '
                                                                          'Crystalia '
                                                                          'data '
                                                                          'model '
                                                                          'the '
                                                                          'catalog '
                                                                          'was '
                                                                          'written '
                                                                          'with, '
                                                                          'as '
                                                                          'https://w3id.org/crystalia/schema/<version>',
                                                           'name': 'conformsTo'},
                                            'identifier': {'description': 'External '
                                                                          'identifiers '
                                                                          'of the '
                                                                          'dataset, '
                                                                          'such as '
                                                                          'a DOI '
                                                                          'or an '
                                                                          'accession '
                                                                          'number',
                                                           'name': 'identifier'},
                                            'label': {'description': 'A display '
                                                                     'name for the '
                                                                     'catalog, by '
                                                                     'default the '
                                                                     'labels of '
                                                                     'its root '
                                                                     'items',
                                                      'name': 'label',
                                                      'required': True},
                                            'license': {'description': 'The URI of '
                                                                       'the '
                                                                       'licence '
                                                                       'the '
                                                                       'dataset is '
                                                                       'under, for '
                                                                       'example '
                                                                       'https://spdx.org/licenses/CC-BY-4.0',
                                                        'name': 'license'},
                                            'wasDerivedFrom': {'description': 'The '
                                                                              'catalogs '
                                                                              'a '
                                                                              'merged '
                                                                              'catalog '
                                                                              'combines. '
                                                                              'Relations '
                                                                              'between '
                                                                              'the '
                                                                              'datasets '
                                                                              'themselves '
                                                                              'go '
                                                                              'on '
                                                                              'their '
                                                                              'root '
                                                                              'items',
                                                               'name': 'wasDerivedFrom',
                                                               'range': 'Catalog'},
                                            'wasGeneratedBy': {'description': 'The '
                                                                              'survey '
                                                                              'that '
                                                                              'wrote '
                                                                              'the '
                                                                              'catalog. '
                                                                              'Set '
                                                                              'on '
                                                                              'every '
                                                                              'catalog '
                                                                              'a '
                                                                              'survey '
                                                                              'writes; '
                                                                              'a '
                                                                              'merged '
                                                                              'catalog '
                                                                              'names '
                                                                              'its '
                                                                              'sources '
                                                                              'with '
                                                                              'wasDerivedFrom',
                                                               'name': 'wasGeneratedBy',
                                                               'range': 'Survey'}},
                             'slots': ['wasGeneratedBy',
                                       'wasDerivedFrom',
                                       'hasRoot',
                                       'itemCount',
                                       'descriptorCount',
                                       'identifier',
                                       'license',
                                       'conformsTo']},
                 'Collector': {'class_uri': 'crys:Collector',
                               'description': 'The collector software that ran a '
                                              'survey. Content-addressed: one node '
                                              'per (name, version, build), reused '
                                              'across surveys.',
                               'from_schema': 'https://w3id.org/crystalia',
                               'is_a': 'SoftwareAgent',
                               'name': 'Collector'},
                 'DescribableEntity': {'class_uri': 'crys:DescribableEntity',
                                       'description': 'An entity that descriptors '
                                                      'can describe, either an '
                                                      'item or another descriptor',
                                       'from_schema': 'https://w3id.org/crystalia',
                                       'is_a': 'Entity',
                                       'name': 'DescribableEntity',
                                       'slots': ['hasDescriptor']},
                 'Descriptor': {'class_uri': 'crys:Descriptor',
                                'description': 'A content-addressed descriptor for '
                                               'the whole or part of an item or '
                                               'another descriptor. Its id is '
                                               'minted by the canonical encoder '
                                               'from its type, its intrinsic '
                                               'fields and its child descriptor '
                                               'ids; coverage is not stored.',
                                'from_schema': 'https://w3id.org/crystalia',
                                'is_a': 'DescribableEntity',
                                'name': 'Descriptor',
                                'slot_usage': {'value': {'description': 'The value '
                                                                        'of the '
                                                                        'descriptor',
                                                         'name': 'value',
                                                         'required': True}},
                                'slots': ['hasType',
                                          'value',
                                          'offset',
                                          'length',
                                          'total',
                                          'assertedCoverage',
                                          'producedByMethod']},
                 'Host': {'class_uri': 'crys:Host',
                          'description': 'A machine, named by its hostname: where '
                                         'a survey ran, or where a storage '
                                         'location lives. Content-addressed: one '
                                         'node per hostname.',
                          'from_schema': 'https://w3id.org/crystalia',
                          'is_a': 'Location',
                          'name': 'Host',
                          'slots': ['operatingSystem']},
                 'Item': {'class_uri': 'crys:Item',
                          'description': 'An individual item, for example a file '
                                         'or a directory',
                          'from_schema': 'https://w3id.org/crystalia',
                          'is_a': 'DescribableEntity',
                          'name': 'Item',
                          'slot_usage': {'alternateOf': {'description': 'An item '
                                                                        'holding '
                                                                        'the same '
                                                                        'data in '
                                                                        'another '
                                                                        'form, '
                                                                        'such as a '
                                                                        're-compressed '
                                                                        'or '
                                                                        're-packaged '
                                                                        'copy. An '
                                                                        'exact '
                                                                        'copy '
                                                                        'needs no '
                                                                        'link: it '
                                                                        'shares '
                                                                        'its '
                                                                        'descriptors',
                                                         'name': 'alternateOf',
                                                         'range': 'Item'},
                                         'atLocation': {'description': 'Where this '
                                                                       'copy of '
                                                                       'the data '
                                                                       'can be '
                                                                       'found. Set '
                                                                       'on a root '
                                                                       'item only; '
                                                                       'the '
                                                                       'address of '
                                                                       'any other '
                                                                       'item is '
                                                                       "the root's "
                                                                       'locator '
                                                                       'followed '
                                                                       'by the '
                                                                       'names '
                                                                       'along '
                                                                       'isPartOf',
                                                        'name': 'atLocation',
                                                        'range': 'StorageLocation'},
                                         'hadPrimarySource': {'description': 'The '
                                                                             'authoritative '
                                                                             'original '
                                                                             'this '
                                                                             "item's "
                                                                             'data '
                                                                             'was '
                                                                             'taken '
                                                                             'from',
                                                              'name': 'hadPrimarySource',
                                                              'range': 'Item'},
                                         'isPartOf': {'description': 'The parent '
                                                                     'item, for '
                                                                     'example the '
                                                                     'directory '
                                                                     'containing a '
                                                                     'file',
                                                      'name': 'isPartOf',
                                                      'range': 'Item'},
                                         'label': {'description': 'The name of the '
                                                                  'item within its '
                                                                  'parent, never a '
                                                                  'path. A root '
                                                                  'item is named '
                                                                  'after the '
                                                                  'folder the '
                                                                  'survey started '
                                                                  'from',
                                                   'name': 'label',
                                                   'required': True},
                                         'wasDerivedFrom': {'description': 'Items '
                                                                           'this '
                                                                           'item '
                                                                           'was '
                                                                           'computed '
                                                                           'from, '
                                                                           'such '
                                                                           'as by '
                                                                           'filtering, '
                                                                           'cleaning '
                                                                           'or '
                                                                           'joining',
                                                            'name': 'wasDerivedFrom',
                                                            'range': 'Item'},
                                         'wasRevisionOf': {'description': 'The '
                                                                          'earlier '
                                                                          'versions '
                                                                          'this '
                                                                          'item '
                                                                          'revises, '
                                                                          'when '
                                                                          'records '
                                                                          'were '
                                                                          'added, '
                                                                          'corrected '
                                                                          'or '
                                                                          'removed',
                                                           'name': 'wasRevisionOf',
                                                           'range': 'Item'}},
                          'slots': ['isPartOf',
                                    'itemKind',
                                    'atLocation',
                                    'alternateOf',
                                    'wasRevisionOf',
                                    'wasDerivedFrom',
                                    'hadPrimarySource']},
                 'Method': {'class_uri': 'crys:Method',
                            'description': 'A method used to generate descriptors. '
                                           'Content-addressed: one node per (name, '
                                           'canonical parameter set), reused '
                                           'across surveys.',
                            'from_schema': 'https://w3id.org/crystalia',
                            'is_a': 'Plan',
                            'name': 'Method',
                            'slot_usage': {'comment': {'description': 'What the '
                                                                      'method '
                                                                      'computes',
                                                       'name': 'comment'},
                                           'label': {'description': 'The name of '
                                                                    'the method',
                                                     'name': 'label',
                                                     'required': True}},
                            'slots': ['parameters']},
                 'StorageLocation': {'class_uri': 'crys:StorageLocation',
                                     'description': 'The absolute address of one '
                                                    'copy of a dataset. '
                                                    'Content-addressed: one node '
                                                    'per locator. The same data at '
                                                    'two addresses is two storage '
                                                    'locations whose root items '
                                                    'share their descriptors.',
                                     'from_schema': 'https://w3id.org/crystalia',
                                     'is_a': 'Location',
                                     'name': 'StorageLocation',
                                     'slot_usage': {'label': {'description': 'A '
                                                                             'short '
                                                                             'display '
                                                                             'name, '
                                                                             'by '
                                                                             'default '
                                                                             'the '
                                                                             'locator',
                                                              'name': 'label'},
                                                    'locator': {'name': 'locator',
                                                                'required': True}},
                                     'slots': ['onHost']},
                 'Survey': {'class_uri': 'crys:Survey',
                            'description': 'One run of the collector: when and '
                                           'where it ran, which collector and '
                                           'operator ran it, which methods it used '
                                           'and which root items it scanned.',
                            'from_schema': 'https://w3id.org/crystalia',
                            'is_a': 'Activity',
                            'name': 'Survey',
                            'slot_usage': {'atLocation': {'description': 'The host '
                                                                         'the '
                                                                         'survey '
                                                                         'ran on',
                                                          'name': 'atLocation',
                                                          'range': 'Host'},
                                           'label': {'description': 'A short name '
                                                                    'for the '
                                                                    'survey, by '
                                                                    'default its '
                                                                    'root items '
                                                                    'and start '
                                                                    'time',
                                                     'name': 'label',
                                                     'required': True},
                                           'qualifiedAssociation': {'description': 'One '
                                                                                   'association '
                                                                                   'per '
                                                                                   'method, '
                                                                                   'pairing '
                                                                                   'the '
                                                                                   'collector '
                                                                                   'with '
                                                                                   'the '
                                                                                   'method '
                                                                                   'it '
                                                                                   'followed',
                                                                    'name': 'qualifiedAssociation'},
                                           'wasAssociatedWith': {'description': 'The '
                                                                                'collector '
                                                                                'that '
                                                                                'ran '
                                                                                'the '
                                                                                'survey '
                                                                                'and '
                                                                                'the '
                                                                                'operator '
                                                                                'who '
                                                                                'started '
                                                                                'it',
                                                                 'name': 'wasAssociatedWith'}},
                            'slots': ['usesMethod',
                                      'usesRoot',
                                      'cliOptions',
                                      'runtimePlatform']}},
     'default_prefix': 'crys',
     'default_range': 'string',
     'description': 'Crystalia is a set of tools for describing and comparing '
                    'datasets: the\n'
                    '[Collector](https://github.com/vladistan/crystalia-collector) '
                    'surveys data,\n'
                    'Viz shows and compares the results, and the Tower coordinates '
                    'the work.\n'
                    'This data model is the format they share. It describes a '
                    'dataset by its\n'
                    'content, so that two copies of the same data can be '
                    'recognised wherever\n'
                    'they are stored and whatever they are called.\n'
                    '\n'
                    'A [Survey](#survey) walks a dataset and writes a '
                    '[Catalog](#catalog). The\n'
                    'catalog lists its root items. Every file and directory under '
                    'a root is an\n'
                    '[Item](#item), linked to its parent with '
                    '[isPartOf](#slot-item_ispartof)\n'
                    'and named by its label, which is its name within that '
                    'parent.\n'
                    '\n'
                    'Each item carries [Descriptors](#descriptor): facts computed '
                    'from its\n'
                    'content, such as a hash, a size or a format. The descriptor '
                    'of a directory\n'
                    'is built from the names and descriptors of its children, so '
                    'one descriptor\n'
                    'stands for a whole tree. The id of a descriptor is computed '
                    'from its type,\n'
                    'its values and its child descriptors. Equal content therefore '
                    'gives the\n'
                    'same descriptor in every catalog, and two datasets are '
                    'compared by the\n'
                    'descriptors they share.\n'
                    '\n'
                    'Where the data is kept is recorded apart from what the data '
                    'is. A root\n'
                    'item points to a [StorageLocation](#storagelocation), whose\n'
                    '[locator](#slot-locator) is the address of that copy. No '
                    'other item stores\n'
                    'an address.\n'
                    '\n'
                    'Provenance follows [W3C PROV](https://www.w3.org/TR/prov-o/). '
                    'A survey is\n'
                    'an [Activity](#activity): a [Collector](#collector) ran it '
                    'for an operator,\n'
                    'a [Person](#person) or a [SoftwareAgent](#softwareagent), on '
                    'a\n'
                    '[Host](#host), following [Methods](#method), and it generated '
                    'the catalog.\n'
                    'Items, descriptors, catalogs and methods are '
                    '[entities](#entity). The\n'
                    'PROV, [Dublin '
                    'Core](https://www.dublincore.org/specifications/dublin-core/dcmi-terms/)\n'
                    'and [schema.org](https://schema.org/) terms the model uses '
                    'are defined in\n'
                    'the imported `prov`, `dcterms` and `schemaorg` schemas.\n'
                    '\n'
                    'The schema gives the shape of the data. The rules for each '
                    'descriptor\n'
                    'type are in the Python type registry, '
                    '`crystalia_data_model.types`: which\n'
                    'fields a type requires, how strong it is as evidence, and how '
                    'much of an\n'
                    'item it covers. The [consumer '
                    'contract](../consumer-contract/) lists what\n'
                    'a tool that reads or writes catalogs must do.',
     'enums': {'ItemKind': {'description': 'The kind of an item',
                            'from_schema': 'https://w3id.org/crystalia',
                            'name': 'ItemKind',
                            'permissible_values': {'directory': {'description': 'A '
                                                                                'directory, '
                                                                                'including '
                                                                                'the '
                                                                                'root '
                                                                                'of '
                                                                                'a '
                                                                                'survey',
                                                                 'text': 'directory'},
                                                   'file': {'description': 'A file',
                                                            'text': 'file'}}}},
     'id': 'https://w3id.org/crystalia',
     'imports': ['linkml:types', 'prov', 'dcterms', 'schemaorg'],
     'license': 'MIT',
     'metamodel_version': '1.12.0',
     'name': 'crystalia-datamodel',
     'prefixes': {'cryd': {'prefix_prefix': 'cryd',
                           'prefix_reference': 'https://w3id.org/crystalia/data/'},
                  'crys': {'prefix_prefix': 'crys',
                           'prefix_reference': 'https://w3id.org/crystalia/'},
                  'dct': {'prefix_prefix': 'dct',
                          'prefix_reference': 'http://purl.org/dc/terms/'},
                  'linkml': {'prefix_prefix': 'linkml',
                             'prefix_reference': 'https://w3id.org/linkml/'},
                  'prov': {'prefix_prefix': 'prov',
                           'prefix_reference': 'http://www.w3.org/ns/prov#'},
                  'qudt': {'prefix_prefix': 'qudt',
                           'prefix_reference': 'http://qudt.org/schema/qudt/'},
                  'rdf': {'prefix_prefix': 'rdf',
                          'prefix_reference': 'http://www.w3.org/1999/02/22-rdf-syntax-ns#'},
                  'rdfs': {'prefix_prefix': 'rdfs',
                           'prefix_reference': 'http://www.w3.org/2000/01/rdf-schema#'},
                  'schema': {'prefix_prefix': 'schema',
                             'prefix_reference': 'http://schema.org/'},
                  'unit': {'prefix_prefix': 'unit',
                           'prefix_reference': 'http://qudt.org/vocab/unit/'},
                  'xml': {'prefix_prefix': 'xml',
                          'prefix_reference': 'http://www.w3.org/XML/1998/namespace'},
                  'xsd': {'prefix_prefix': 'xsd',
                          'prefix_reference': 'http://www.w3.org/2001/XMLSchema#'}},
     'see_also': ['https://vladistan.github.com/crystalia-collector'],
     'slots': {'assertedCoverage': {'description': 'Coverage asserted by an opaque '
                                                   'producer, in [0, 1]. Used only '
                                                   'by the `asserted` descriptor '
                                                   "type; every other type's "
                                                   'coverage is computed.',
                                    'domain_of': ['Descriptor'],
                                    'from_schema': 'https://w3id.org/crystalia',
                                    'maximum_value': 1,
                                    'minimum_value': 0,
                                    'multivalued': False,
                                    'name': 'assertedCoverage',
                                    'range': 'float',
                                    'required': False,
                                    'slot_uri': 'crys:assertedCoverage'},
               'cliOptions': {'description': 'The resolved invocation options the '
                                             'survey ran with, after defaults '
                                             '(e.g. methods, exclude, workers, '
                                             'format)',
                              'domain_of': ['Survey'],
                              'from_schema': 'https://w3id.org/crystalia',
                              'multivalued': False,
                              'name': 'cliOptions',
                              'range': 'string',
                              'required': False,
                              'slot_uri': 'crys:cliOptions'},
               'descriptorCount': {'description': 'The number of distinct '
                                                  'descriptors in the catalog, '
                                                  'child descriptors included',
                                   'domain_of': ['Catalog'],
                                   'from_schema': 'https://w3id.org/crystalia',
                                   'minimum_value': 0,
                                   'multivalued': False,
                                   'name': 'descriptorCount',
                                   'range': 'integer',
                                   'required': False,
                                   'slot_uri': 'crys:descriptorCount'},
               'hasDescriptor': {'description': 'The descriptors associated with '
                                                'an item, or the child descriptors '
                                                'of a composite descriptor',
                                 'domain_of': ['DescribableEntity'],
                                 'from_schema': 'https://w3id.org/crystalia',
                                 'multivalued': True,
                                 'name': 'hasDescriptor',
                                 'range': 'Descriptor',
                                 'slot_uri': 'crys:hasDescriptor'},
               'hasRoot': {'description': 'The root items of the catalog, one '
                                          'directory item per source root. Every '
                                          'other item is reached from a root '
                                          'through isPartOf.',
                           'domain_of': ['Catalog'],
                           'from_schema': 'https://w3id.org/crystalia',
                           'is_a': 'hadMember',
                           'multivalued': True,
                           'name': 'hasRoot',
                           'range': 'Item',
                           'required': False,
                           'slot_uri': 'crys:hasRoot'},
               'hasType': {'description': 'The type of the descriptor (a '
                                          '`cryd:desc-type/<name>` IRI resolved by '
                                          'the type registry)',
                           'domain_of': ['Descriptor'],
                           'from_schema': 'https://w3id.org/crystalia',
                           'multivalued': False,
                           'name': 'hasType',
                           'range': 'uriorcurie',
                           'required': True,
                           'slot_uri': 'crys:hasType'},
               'itemCount': {'description': 'The number of items in the catalog, '
                                            'files and directories together',
                             'domain_of': ['Catalog'],
                             'from_schema': 'https://w3id.org/crystalia',
                             'minimum_value': 0,
                             'multivalued': False,
                             'name': 'itemCount',
                             'range': 'integer',
                             'required': False,
                             'slot_uri': 'crys:itemCount'},
               'itemKind': {'description': 'Whether the item is a file or a '
                                           'directory. Optional so older catalogs '
                                           'stay valid; a directory with no rollup '
                                           'descriptor must set it.',
                            'domain_of': ['Item'],
                            'from_schema': 'https://w3id.org/crystalia',
                            'multivalued': False,
                            'name': 'itemKind',
                            'range': 'ItemKind',
                            'required': False,
                            'slot_uri': 'crys:itemKind'},
               'length': {'description': 'The number of bytes hashed. Required on '
                                         'hash descriptors and part of their '
                                         'identity; absent on all other '
                                         'descriptors.',
                          'domain_of': ['Descriptor'],
                          'from_schema': 'https://w3id.org/crystalia',
                          'minimum_value': 0,
                          'multivalued': False,
                          'name': 'length',
                          'range': 'integer',
                          'required': False,
                          'slot_uri': 'crys:length',
                          'unit': {'ucum_code': 'byte'}},
               'offset': {'description': 'The starting byte offset of a positional '
                                         'descriptor. Permitted only on positional '
                                         'descriptors; part of their identity.',
                          'domain_of': ['Descriptor'],
                          'from_schema': 'https://w3id.org/crystalia',
                          'minimum_value': 0,
                          'multivalued': False,
                          'name': 'offset',
                          'range': 'integer',
                          'required': False,
                          'slot_uri': 'crys:offset',
                          'unit': {'ucum_code': 'byte'}},
               'onHost': {'description': 'The host a storage location lives on. '
                                         'Set for a local or mounted path; left '
                                         'out for an address that names no '
                                         'machine, such as a bucket.',
                          'domain_of': ['StorageLocation'],
                          'from_schema': 'https://w3id.org/crystalia',
                          'multivalued': False,
                          'name': 'onHost',
                          'range': 'Host',
                          'required': False,
                          'slot_uri': 'crys:onHost'},
               'parameters': {'description': 'The canonical parameter string of a '
                                             'method (sorted, length-prefixed '
                                             '`key=len:value` lines). Part of the '
                                             "method's content address.",
                              'domain_of': ['Method'],
                              'from_schema': 'https://w3id.org/crystalia',
                              'multivalued': False,
                              'name': 'parameters',
                              'range': 'string',
                              'required': False,
                              'slot_uri': 'crys:parameters'},
               'producedByMethod': {'description': 'The methods that produced this '
                                                   'descriptor. Not part of the '
                                                   "descriptor's identity: every "
                                                   'method that derives the same '
                                                   'content adds itself here.',
                                    'domain_of': ['Descriptor'],
                                    'from_schema': 'https://w3id.org/crystalia',
                                    'multivalued': True,
                                    'name': 'producedByMethod',
                                    'range': 'Method',
                                    'required': False,
                                    'slot_uri': 'crys:producedByMethod'},
               'total': {'description': 'The number of parts expected by a '
                                        'region/stream composite. Required on '
                                        'region composites, forbidden everywhere '
                                        'else (folder rollups are complete by '
                                        'construction and carry no total).',
                         'domain_of': ['Descriptor'],
                         'from_schema': 'https://w3id.org/crystalia',
                         'minimum_value': 1,
                         'multivalued': False,
                         'name': 'total',
                         'range': 'integer',
                         'required': False,
                         'slot_uri': 'crys:total'},
               'usesMethod': {'description': 'The methods used by the survey',
                              'domain_of': ['Survey'],
                              'from_schema': 'https://w3id.org/crystalia',
                              'is_a': 'used',
                              'multivalued': True,
                              'name': 'usesMethod',
                              'range': 'Method',
                              'related_mappings': ['prov:hadPlan'],
                              'required': False,
                              'slot_uri': 'crys:usesMethod'},
               'usesRoot': {'description': 'The root items the survey scanned, one '
                                           'per source root',
                            'domain_of': ['Survey'],
                            'from_schema': 'https://w3id.org/crystalia',
                            'is_a': 'used',
                            'multivalued': True,
                            'name': 'usesRoot',
                            'range': 'Item',
                            'required': False,
                            'slot_uri': 'crys:usesRoot'}},
     'source_file': 'src/crystalia_data_model/schema/linkml_crystalia.yaml',
     'title': 'Crystalia Data Model',
     'version': '4.0.0'} )

class ItemKind(str, Enum):
    """
    The kind of an item
    """
    file = "file"
    """
    A file
    """
    directory = "directory"
    """
    A directory, including the root of a survey
    """



class Thing(ConfiguredBaseModel):
    """
    Anything that has an id, and optionally a label and a comment
    """
    linkml_meta: ClassVar[LinkMLMeta] = LinkMLMeta({'class_uri': 'crys:Thing',
         'description': 'Anything that has an id, and optionally a label and a comment',
         'from_schema': 'https://w3id.org/crystalia/base',
         'name': 'Thing',
         'slots': ['id', 'label', 'comment']})

    id: str = Field(default=..., description="""A unique identifier""", json_schema_extra = { "linkml_meta": {'description': 'A unique identifier',
         'domain_of': ['Thing'],
         'from_schema': 'https://w3id.org/crystalia/base',
         'identifier': True,
         'name': 'id',
         'owner': 'Thing',
         'range': 'uriorcurie',
         'required': True} })
    label: Optional[str] = Field(default=None, description="""A human-readable label""", json_schema_extra = { "linkml_meta": {'description': 'A human-readable label',
         'domain_of': ['Thing'],
         'from_schema': 'https://w3id.org/crystalia/base',
         'name': 'label',
         'owner': 'Thing',
         'range': 'string',
         'required': False,
         'slot_uri': 'rdfs:label'} })
    comment: Optional[str] = Field(default=None, description="""A free-text description""", json_schema_extra = { "linkml_meta": {'description': 'A free-text description',
         'domain_of': ['Thing'],
         'from_schema': 'https://w3id.org/crystalia/base',
         'name': 'comment',
         'owner': 'Thing',
         'range': 'string',
         'required': False,
         'slot_uri': 'rdfs:comment'} })


class Entity(Thing):
    """
    A physical, digital or conceptual thing with some fixed aspects
    """
    linkml_meta: ClassVar[LinkMLMeta] = LinkMLMeta({'class_uri': 'prov:Entity',
         'description': 'A physical, digital or conceptual thing with some fixed '
                        'aspects',
         'from_schema': 'http://www.w3.org/ns/prov',
         'is_a': 'Thing',
         'name': 'Entity'})

    id: str = Field(default=..., description="""A unique identifier""", json_schema_extra = { "linkml_meta": {'description': 'A unique identifier',
         'domain_of': ['Thing'],
         'from_schema': 'https://w3id.org/crystalia/base',
         'identifier': True,
         'name': 'id',
         'owner': 'Entity',
         'range': 'uriorcurie',
         'required': True} })
    label: Optional[str] = Field(default=None, description="""A human-readable label""", json_schema_extra = { "linkml_meta": {'description': 'A human-readable label',
         'domain_of': ['Thing'],
         'from_schema': 'https://w3id.org/crystalia/base',
         'name': 'label',
         'owner': 'Entity',
         'range': 'string',
         'required': False,
         'slot_uri': 'rdfs:label'} })
    comment: Optional[str] = Field(default=None, description="""A free-text description""", json_schema_extra = { "linkml_meta": {'description': 'A free-text description',
         'domain_of': ['Thing'],
         'from_schema': 'https://w3id.org/crystalia/base',
         'name': 'comment',
         'owner': 'Entity',
         'range': 'string',
         'required': False,
         'slot_uri': 'rdfs:comment'} })


class Plan(Entity):
    """
    An entity that describes how an activity is carried out
    """
    linkml_meta: ClassVar[LinkMLMeta] = LinkMLMeta({'class_uri': 'prov:Plan',
         'description': 'An entity that describes how an activity is carried out',
         'from_schema': 'http://www.w3.org/ns/prov',
         'is_a': 'Entity',
         'name': 'Plan'})

    id: str = Field(default=..., description="""A unique identifier""", json_schema_extra = { "linkml_meta": {'description': 'A unique identifier',
         'domain_of': ['Thing'],
         'from_schema': 'https://w3id.org/crystalia/base',
         'identifier': True,
         'name': 'id',
         'owner': 'Plan',
         'range': 'uriorcurie',
         'required': True} })
    label: Optional[str] = Field(default=None, description="""A human-readable label""", json_schema_extra = { "linkml_meta": {'description': 'A human-readable label',
         'domain_of': ['Thing'],
         'from_schema': 'https://w3id.org/crystalia/base',
         'name': 'label',
         'owner': 'Plan',
         'range': 'string',
         'required': False,
         'slot_uri': 'rdfs:label'} })
    comment: Optional[str] = Field(default=None, description="""A free-text description""", json_schema_extra = { "linkml_meta": {'description': 'A free-text description',
         'domain_of': ['Thing'],
         'from_schema': 'https://w3id.org/crystalia/base',
         'name': 'comment',
         'owner': 'Plan',
         'range': 'string',
         'required': False,
         'slot_uri': 'rdfs:comment'} })


class Collection(Entity):
    """
    An entity that gives a structure to its member entities
    """
    linkml_meta: ClassVar[LinkMLMeta] = LinkMLMeta({'class_uri': 'prov:Collection',
         'description': 'An entity that gives a structure to its member entities',
         'from_schema': 'http://www.w3.org/ns/prov',
         'is_a': 'Entity',
         'name': 'Collection'})

    id: str = Field(default=..., description="""A unique identifier""", json_schema_extra = { "linkml_meta": {'description': 'A unique identifier',
         'domain_of': ['Thing'],
         'from_schema': 'https://w3id.org/crystalia/base',
         'identifier': True,
         'name': 'id',
         'owner': 'Collection',
         'range': 'uriorcurie',
         'required': True} })
    label: Optional[str] = Field(default=None, description="""A human-readable label""", json_schema_extra = { "linkml_meta": {'description': 'A human-readable label',
         'domain_of': ['Thing'],
         'from_schema': 'https://w3id.org/crystalia/base',
         'name': 'label',
         'owner': 'Collection',
         'range': 'string',
         'required': False,
         'slot_uri': 'rdfs:label'} })
    comment: Optional[str] = Field(default=None, description="""A free-text description""", json_schema_extra = { "linkml_meta": {'description': 'A free-text description',
         'domain_of': ['Thing'],
         'from_schema': 'https://w3id.org/crystalia/base',
         'name': 'comment',
         'owner': 'Collection',
         'range': 'string',
         'required': False,
         'slot_uri': 'rdfs:comment'} })


class Activity(Thing):
    """
    Something that happens over a period of time and acts on entities
    """
    linkml_meta: ClassVar[LinkMLMeta] = LinkMLMeta({'class_uri': 'prov:Activity',
         'description': 'Something that happens over a period of time and acts on '
                        'entities',
         'from_schema': 'http://www.w3.org/ns/prov',
         'is_a': 'Thing',
         'name': 'Activity',
         'slots': ['startedAtTime',
                   'endedAtTime',
                   'wasAssociatedWith',
                   'qualifiedAssociation',
                   'atLocation']})

    startedAtTime: Optional[datetime ] = Field(default=None, description="""When an activity started""", json_schema_extra = { "linkml_meta": {'description': 'When an activity started',
         'domain_of': ['Activity'],
         'from_schema': 'http://www.w3.org/ns/prov',
         'name': 'startedAtTime',
         'owner': 'Activity',
         'range': 'datetime',
         'slot_uri': 'prov:startedAtTime'} })
    endedAtTime: Optional[datetime ] = Field(default=None, description="""When an activity ended""", json_schema_extra = { "linkml_meta": {'description': 'When an activity ended',
         'domain_of': ['Activity'],
         'from_schema': 'http://www.w3.org/ns/prov',
         'name': 'endedAtTime',
         'owner': 'Activity',
         'range': 'datetime',
         'slot_uri': 'prov:endedAtTime'} })
    wasAssociatedWith: Optional[list[str]] = Field(default=None, description="""An agent that had a role in an activity""", json_schema_extra = { "linkml_meta": {'description': 'An agent that had a role in an activity',
         'domain_of': ['Activity'],
         'from_schema': 'http://www.w3.org/ns/prov',
         'multivalued': True,
         'name': 'wasAssociatedWith',
         'owner': 'Activity',
         'range': 'Agent',
         'slot_uri': 'prov:wasAssociatedWith'} })
    qualifiedAssociation: Optional[list[str]] = Field(default=None, description="""An association that says which agent followed which plan in an activity""", json_schema_extra = { "linkml_meta": {'description': 'An association that says which agent followed which plan in '
                        'an activity',
         'domain_of': ['Activity'],
         'from_schema': 'http://www.w3.org/ns/prov',
         'multivalued': True,
         'name': 'qualifiedAssociation',
         'owner': 'Activity',
         'range': 'Association',
         'slot_uri': 'prov:qualifiedAssociation'} })
    atLocation: Optional[str] = Field(default=None, description="""Where an activity happened or where an entity is""", json_schema_extra = { "linkml_meta": {'description': 'Where an activity happened or where an entity is',
         'domain_of': ['Activity', 'Item'],
         'from_schema': 'http://www.w3.org/ns/prov',
         'name': 'atLocation',
         'owner': 'Activity',
         'range': 'Location',
         'slot_uri': 'prov:atLocation'} })
    id: str = Field(default=..., description="""A unique identifier""", json_schema_extra = { "linkml_meta": {'description': 'A unique identifier',
         'domain_of': ['Thing'],
         'from_schema': 'https://w3id.org/crystalia/base',
         'identifier': True,
         'name': 'id',
         'owner': 'Activity',
         'range': 'uriorcurie',
         'required': True} })
    label: Optional[str] = Field(default=None, description="""A human-readable label""", json_schema_extra = { "linkml_meta": {'description': 'A human-readable label',
         'domain_of': ['Thing'],
         'from_schema': 'https://w3id.org/crystalia/base',
         'name': 'label',
         'owner': 'Activity',
         'range': 'string',
         'required': False,
         'slot_uri': 'rdfs:label'} })
    comment: Optional[str] = Field(default=None, description="""A free-text description""", json_schema_extra = { "linkml_meta": {'description': 'A free-text description',
         'domain_of': ['Thing'],
         'from_schema': 'https://w3id.org/crystalia/base',
         'name': 'comment',
         'owner': 'Activity',
         'range': 'string',
         'required': False,
         'slot_uri': 'rdfs:comment'} })


class Agent(Thing):
    """
    Something that bears responsibility for an activity
    """
    linkml_meta: ClassVar[LinkMLMeta] = LinkMLMeta({'class_uri': 'prov:Agent',
         'description': 'Something that bears responsibility for an activity',
         'from_schema': 'http://www.w3.org/ns/prov',
         'is_a': 'Thing',
         'name': 'Agent',
         'slot_usage': {'label': {'name': 'label', 'required': True}},
         'slots': ['actedOnBehalfOf']})

    actedOnBehalfOf: Optional[list[str]] = Field(default=None, description="""An agent this agent acted for and answers to""", json_schema_extra = { "linkml_meta": {'description': 'An agent this agent acted for and answers to',
         'domain_of': ['Agent'],
         'from_schema': 'http://www.w3.org/ns/prov',
         'multivalued': True,
         'name': 'actedOnBehalfOf',
         'owner': 'Agent',
         'range': 'Agent',
         'slot_uri': 'prov:actedOnBehalfOf'} })
    id: str = Field(default=..., description="""A unique identifier""", json_schema_extra = { "linkml_meta": {'description': 'A unique identifier',
         'domain_of': ['Thing'],
         'from_schema': 'https://w3id.org/crystalia/base',
         'identifier': True,
         'name': 'id',
         'owner': 'Agent',
         'range': 'uriorcurie',
         'required': True} })
    label: str = Field(default=..., description="""A human-readable label""", json_schema_extra = { "linkml_meta": {'description': 'A human-readable label',
         'domain_of': ['Thing'],
         'from_schema': 'http://www.w3.org/ns/prov',
         'name': 'label',
         'owner': 'Agent',
         'range': 'string',
         'required': True,
         'slot_uri': 'rdfs:label'} })
    comment: Optional[str] = Field(default=None, description="""A free-text description""", json_schema_extra = { "linkml_meta": {'description': 'A free-text description',
         'domain_of': ['Thing'],
         'from_schema': 'https://w3id.org/crystalia/base',
         'name': 'comment',
         'owner': 'Agent',
         'range': 'string',
         'required': False,
         'slot_uri': 'rdfs:comment'} })


class Person(Agent):
    """
    An agent that is a human. Its id is the person's own URI, such as an ORCID, when there is one.
    """
    linkml_meta: ClassVar[LinkMLMeta] = LinkMLMeta({'class_uri': 'prov:Person',
         'description': "An agent that is a human. Its id is the person's own URI, "
                        'such as an ORCID, when there is one.',
         'from_schema': 'http://www.w3.org/ns/prov',
         'is_a': 'Agent',
         'name': 'Person',
         'notes': ['PROV gives a person no properties. If more is needed, describe a '
                   'person with FOAF (name, account, homepage) and type the node '
                   'foaf:Person as well.']})

    actedOnBehalfOf: Optional[list[str]] = Field(default=None, description="""An agent this agent acted for and answers to""", json_schema_extra = { "linkml_meta": {'description': 'An agent this agent acted for and answers to',
         'domain_of': ['Agent'],
         'from_schema': 'http://www.w3.org/ns/prov',
         'multivalued': True,
         'name': 'actedOnBehalfOf',
         'owner': 'Person',
         'range': 'Agent',
         'slot_uri': 'prov:actedOnBehalfOf'} })
    id: str = Field(default=..., description="""A unique identifier""", json_schema_extra = { "linkml_meta": {'description': 'A unique identifier',
         'domain_of': ['Thing'],
         'from_schema': 'https://w3id.org/crystalia/base',
         'identifier': True,
         'name': 'id',
         'owner': 'Person',
         'range': 'uriorcurie',
         'required': True} })
    label: str = Field(default=..., description="""A human-readable label""", json_schema_extra = { "linkml_meta": {'description': 'A human-readable label',
         'domain_of': ['Thing'],
         'from_schema': 'http://www.w3.org/ns/prov',
         'name': 'label',
         'owner': 'Person',
         'range': 'string',
         'required': True,
         'slot_uri': 'rdfs:label'} })
    comment: Optional[str] = Field(default=None, description="""A free-text description""", json_schema_extra = { "linkml_meta": {'description': 'A free-text description',
         'domain_of': ['Thing'],
         'from_schema': 'https://w3id.org/crystalia/base',
         'name': 'comment',
         'owner': 'Person',
         'range': 'string',
         'required': False,
         'slot_uri': 'rdfs:comment'} })


class SoftwareAgent(Agent, Entity):
    """
    An agent that is running software. Also an entity, so one release can revise another. PROV gives it no properties; the version, build identifier and repository are added here from schema.org and Dublin Core.
    """
    linkml_meta: ClassVar[LinkMLMeta] = LinkMLMeta({'class_uri': 'prov:SoftwareAgent',
         'description': 'An agent that is running software. Also an entity, so one '
                        'release can revise another. PROV gives it no properties; the '
                        'version, build identifier and repository are added here from '
                        'schema.org and Dublin Core.',
         'from_schema': 'http://www.w3.org/ns/prov',
         'is_a': 'Agent',
         'mixins': ['Entity'],
         'name': 'SoftwareAgent',
         'slot_usage': {'identifier': {'description': 'The exact build: a commit id, a '
                                                      'package URL such as '
                                                      'pkg:pypi/name@version, or a '
                                                      'Software Heritage id',
                                       'name': 'identifier'},
                        'wasRevisionOf': {'description': 'The earlier release this '
                                                         'release replaces',
                                          'name': 'wasRevisionOf',
                                          'range': 'SoftwareAgent'}},
         'slots': ['softwareVersion', 'identifier', 'codeRepository', 'wasRevisionOf']})

    softwareVersion: Optional[str] = Field(default=None, description="""The version of a piece of software""", json_schema_extra = { "linkml_meta": {'description': 'The version of a piece of software',
         'domain_of': ['SoftwareAgent'],
         'from_schema': 'http://schema.org',
         'multivalued': False,
         'name': 'softwareVersion',
         'owner': 'SoftwareAgent',
         'range': 'string',
         'required': False,
         'slot_uri': 'schema:softwareVersion'} })
    identifier: Optional[list[str]] = Field(default=None, description="""The exact build: a commit id, a package URL such as pkg:pypi/name@version, or a Software Heritage id""", json_schema_extra = { "linkml_meta": {'description': 'The exact build: a commit id, a package URL such as '
                        'pkg:pypi/name@version, or a Software Heritage id',
         'domain_of': ['SoftwareAgent', 'Catalog'],
         'from_schema': 'http://www.w3.org/ns/prov',
         'multivalued': True,
         'name': 'identifier',
         'owner': 'SoftwareAgent',
         'range': 'string',
         'required': False,
         'slot_uri': 'dct:identifier'} })
    codeRepository: Optional[str] = Field(default=None, description="""The URL of the repository where the source code of a piece of software is kept""", json_schema_extra = { "linkml_meta": {'description': 'The URL of the repository where the source code of a piece of '
                        'software is kept',
         'domain_of': ['SoftwareAgent'],
         'from_schema': 'http://schema.org',
         'multivalued': False,
         'name': 'codeRepository',
         'owner': 'SoftwareAgent',
         'range': 'uri',
         'required': False,
         'slot_uri': 'schema:codeRepository'} })
    wasRevisionOf: Optional[list[str]] = Field(default=None, description="""The earlier release this release replaces""", json_schema_extra = { "linkml_meta": {'description': 'The earlier release this release replaces',
         'domain_of': ['SoftwareAgent', 'Item'],
         'from_schema': 'http://www.w3.org/ns/prov',
         'is_a': 'wasDerivedFrom',
         'multivalued': True,
         'name': 'wasRevisionOf',
         'owner': 'SoftwareAgent',
         'range': 'SoftwareAgent',
         'slot_uri': 'prov:wasRevisionOf'} })
    actedOnBehalfOf: Optional[list[str]] = Field(default=None, description="""An agent this agent acted for and answers to""", json_schema_extra = { "linkml_meta": {'description': 'An agent this agent acted for and answers to',
         'domain_of': ['Agent'],
         'from_schema': 'http://www.w3.org/ns/prov',
         'multivalued': True,
         'name': 'actedOnBehalfOf',
         'owner': 'SoftwareAgent',
         'range': 'Agent',
         'slot_uri': 'prov:actedOnBehalfOf'} })
    id: str = Field(default=..., description="""A unique identifier""", json_schema_extra = { "linkml_meta": {'description': 'A unique identifier',
         'domain_of': ['Thing'],
         'from_schema': 'https://w3id.org/crystalia/base',
         'identifier': True,
         'name': 'id',
         'owner': 'SoftwareAgent',
         'range': 'uriorcurie',
         'required': True} })
    label: str = Field(default=..., description="""A human-readable label""", json_schema_extra = { "linkml_meta": {'description': 'A human-readable label',
         'domain_of': ['Thing'],
         'from_schema': 'http://www.w3.org/ns/prov',
         'name': 'label',
         'owner': 'SoftwareAgent',
         'range': 'string',
         'required': True,
         'slot_uri': 'rdfs:label'} })
    comment: Optional[str] = Field(default=None, description="""A free-text description""", json_schema_extra = { "linkml_meta": {'description': 'A free-text description',
         'domain_of': ['Thing'],
         'from_schema': 'https://w3id.org/crystalia/base',
         'name': 'comment',
         'owner': 'SoftwareAgent',
         'range': 'string',
         'required': False,
         'slot_uri': 'rdfs:comment'} })


class Role(Thing):
    """
    The function an agent had in an activity
    """
    linkml_meta: ClassVar[LinkMLMeta] = LinkMLMeta({'class_uri': 'prov:Role',
         'description': 'The function an agent had in an activity',
         'from_schema': 'http://www.w3.org/ns/prov',
         'is_a': 'Thing',
         'name': 'Role',
         'slot_usage': {'label': {'name': 'label', 'required': True}}})

    id: str = Field(default=..., description="""A unique identifier""", json_schema_extra = { "linkml_meta": {'description': 'A unique identifier',
         'domain_of': ['Thing'],
         'from_schema': 'https://w3id.org/crystalia/base',
         'identifier': True,
         'name': 'id',
         'owner': 'Role',
         'range': 'uriorcurie',
         'required': True} })
    label: str = Field(default=..., description="""A human-readable label""", json_schema_extra = { "linkml_meta": {'description': 'A human-readable label',
         'domain_of': ['Thing'],
         'from_schema': 'http://www.w3.org/ns/prov',
         'name': 'label',
         'owner': 'Role',
         'range': 'string',
         'required': True,
         'slot_uri': 'rdfs:label'} })
    comment: Optional[str] = Field(default=None, description="""A free-text description""", json_schema_extra = { "linkml_meta": {'description': 'A free-text description',
         'domain_of': ['Thing'],
         'from_schema': 'https://w3id.org/crystalia/base',
         'name': 'comment',
         'owner': 'Role',
         'range': 'string',
         'required': False,
         'slot_uri': 'rdfs:comment'} })


class Association(Thing):
    """
    The qualified form of wasAssociatedWith: which agent had a role in an activity and which plan it followed
    """
    linkml_meta: ClassVar[LinkMLMeta] = LinkMLMeta({'class_uri': 'prov:Association',
         'description': 'The qualified form of wasAssociatedWith: which agent had a '
                        'role in an activity and which plan it followed',
         'from_schema': 'http://www.w3.org/ns/prov',
         'is_a': 'Thing',
         'name': 'Association',
         'slot_usage': {'label': {'name': 'label', 'required': True}},
         'slots': ['agent', 'hadPlan', 'hadRole']})

    agent: str = Field(default=..., description="""The agent of an association""", json_schema_extra = { "linkml_meta": {'description': 'The agent of an association',
         'domain_of': ['Association'],
         'from_schema': 'http://www.w3.org/ns/prov',
         'name': 'agent',
         'owner': 'Association',
         'range': 'Agent',
         'required': True,
         'slot_uri': 'prov:agent'} })
    hadPlan: Optional[str] = Field(default=None, description="""The plan the agent followed""", json_schema_extra = { "linkml_meta": {'description': 'The plan the agent followed',
         'domain_of': ['Association'],
         'from_schema': 'http://www.w3.org/ns/prov',
         'name': 'hadPlan',
         'owner': 'Association',
         'range': 'Plan',
         'slot_uri': 'prov:hadPlan'} })
    hadRole: Optional[str] = Field(default=None, description="""The role the agent had in the activity""", json_schema_extra = { "linkml_meta": {'description': 'The role the agent had in the activity',
         'domain_of': ['Association'],
         'from_schema': 'http://www.w3.org/ns/prov',
         'name': 'hadRole',
         'owner': 'Association',
         'range': 'Role',
         'slot_uri': 'prov:hadRole'} })
    id: str = Field(default=..., description="""A unique identifier""", json_schema_extra = { "linkml_meta": {'description': 'A unique identifier',
         'domain_of': ['Thing'],
         'from_schema': 'https://w3id.org/crystalia/base',
         'identifier': True,
         'name': 'id',
         'owner': 'Association',
         'range': 'uriorcurie',
         'required': True} })
    label: str = Field(default=..., description="""A human-readable label""", json_schema_extra = { "linkml_meta": {'description': 'A human-readable label',
         'domain_of': ['Thing'],
         'from_schema': 'http://www.w3.org/ns/prov',
         'name': 'label',
         'owner': 'Association',
         'range': 'string',
         'required': True,
         'slot_uri': 'rdfs:label'} })
    comment: Optional[str] = Field(default=None, description="""A free-text description""", json_schema_extra = { "linkml_meta": {'description': 'A free-text description',
         'domain_of': ['Thing'],
         'from_schema': 'https://w3id.org/crystalia/base',
         'name': 'comment',
         'owner': 'Association',
         'range': 'string',
         'required': False,
         'slot_uri': 'rdfs:comment'} })


class Location(Thing):
    """
    An identifiable place, such as a host, a directory or a bucket prefix. PROV gives a location no properties; locator and isPartOf are added here from Crystalia and Dublin Core.
    """
    linkml_meta: ClassVar[LinkMLMeta] = LinkMLMeta({'class_uri': 'prov:Location',
         'description': 'An identifiable place, such as a host, a directory or a '
                        'bucket prefix. PROV gives a location no properties; locator '
                        'and isPartOf are added here from Crystalia and Dublin Core.',
         'from_schema': 'http://www.w3.org/ns/prov',
         'is_a': 'Thing',
         'name': 'Location',
         'slot_usage': {'isPartOf': {'description': 'A larger place that contains this '
                                                    'one, such as the bucket of a '
                                                    'prefix or the site of a host',
                                     'name': 'isPartOf',
                                     'range': 'Location'},
                        'label': {'name': 'label', 'required': True}},
         'slots': ['locator', 'isPartOf']})

    locator: Optional[str] = Field(default=None, description="""The full address of a place as a URI, with scheme and authority, for example file://host/data/minerals, s3://bucket/prefix/ or https://host/path/. A local path carries its hostname, so the same path on two machines is two locators.""", json_schema_extra = { "linkml_meta": {'description': 'The full address of a place as a URI, with scheme and '
                        'authority, for example file://host/data/minerals, '
                        's3://bucket/prefix/ or https://host/path/. A local path '
                        'carries its hostname, so the same path on two machines is two '
                        'locators.',
         'domain_of': ['Location'],
         'from_schema': 'https://w3id.org/crystalia/base',
         'multivalued': False,
         'name': 'locator',
         'owner': 'Location',
         'range': 'uri',
         'required': False,
         'slot_uri': 'crys:locator'} })
    isPartOf: Optional[str] = Field(default=None, description="""A larger place that contains this one, such as the bucket of a prefix or the site of a host""", json_schema_extra = { "linkml_meta": {'description': 'A larger place that contains this one, such as the bucket of '
                        'a prefix or the site of a host',
         'domain_of': ['Location', 'Item'],
         'from_schema': 'http://www.w3.org/ns/prov',
         'multivalued': False,
         'name': 'isPartOf',
         'owner': 'Location',
         'range': 'Location',
         'required': False,
         'slot_uri': 'dct:isPartOf'} })
    id: str = Field(default=..., description="""A unique identifier""", json_schema_extra = { "linkml_meta": {'description': 'A unique identifier',
         'domain_of': ['Thing'],
         'from_schema': 'https://w3id.org/crystalia/base',
         'identifier': True,
         'name': 'id',
         'owner': 'Location',
         'range': 'uriorcurie',
         'required': True} })
    label: str = Field(default=..., description="""A human-readable label""", json_schema_extra = { "linkml_meta": {'description': 'A human-readable label',
         'domain_of': ['Thing'],
         'from_schema': 'http://www.w3.org/ns/prov',
         'name': 'label',
         'owner': 'Location',
         'range': 'string',
         'required': True,
         'slot_uri': 'rdfs:label'} })
    comment: Optional[str] = Field(default=None, description="""A free-text description""", json_schema_extra = { "linkml_meta": {'description': 'A free-text description',
         'domain_of': ['Thing'],
         'from_schema': 'https://w3id.org/crystalia/base',
         'name': 'comment',
         'owner': 'Location',
         'range': 'string',
         'required': False,
         'slot_uri': 'rdfs:comment'} })


class DescribableEntity(Entity):
    """
    An entity that descriptors can describe, either an item or another descriptor
    """
    linkml_meta: ClassVar[LinkMLMeta] = LinkMLMeta({'class_uri': 'crys:DescribableEntity',
         'description': 'An entity that descriptors can describe, either an item or '
                        'another descriptor',
         'from_schema': 'https://w3id.org/crystalia',
         'is_a': 'Entity',
         'name': 'DescribableEntity',
         'slots': ['hasDescriptor']})

    hasDescriptor: Optional[list[str]] = Field(default=None, description="""The descriptors associated with an item, or the child descriptors of a composite descriptor""", json_schema_extra = { "linkml_meta": {'description': 'The descriptors associated with an item, or the child '
                        'descriptors of a composite descriptor',
         'domain_of': ['DescribableEntity'],
         'from_schema': 'https://w3id.org/crystalia',
         'multivalued': True,
         'name': 'hasDescriptor',
         'owner': 'DescribableEntity',
         'range': 'Descriptor',
         'slot_uri': 'crys:hasDescriptor'} })
    id: str = Field(default=..., description="""A unique identifier""", json_schema_extra = { "linkml_meta": {'description': 'A unique identifier',
         'domain_of': ['Thing'],
         'from_schema': 'https://w3id.org/crystalia/base',
         'identifier': True,
         'name': 'id',
         'owner': 'DescribableEntity',
         'range': 'uriorcurie',
         'required': True} })
    label: Optional[str] = Field(default=None, description="""A human-readable label""", json_schema_extra = { "linkml_meta": {'description': 'A human-readable label',
         'domain_of': ['Thing'],
         'from_schema': 'https://w3id.org/crystalia/base',
         'name': 'label',
         'owner': 'DescribableEntity',
         'range': 'string',
         'required': False,
         'slot_uri': 'rdfs:label'} })
    comment: Optional[str] = Field(default=None, description="""A free-text description""", json_schema_extra = { "linkml_meta": {'description': 'A free-text description',
         'domain_of': ['Thing'],
         'from_schema': 'https://w3id.org/crystalia/base',
         'name': 'comment',
         'owner': 'DescribableEntity',
         'range': 'string',
         'required': False,
         'slot_uri': 'rdfs:comment'} })


class Item(DescribableEntity):
    """
    An individual item, for example a file or a directory
    """
    linkml_meta: ClassVar[LinkMLMeta] = LinkMLMeta({'class_uri': 'crys:Item',
         'description': 'An individual item, for example a file or a directory',
         'from_schema': 'https://w3id.org/crystalia',
         'is_a': 'DescribableEntity',
         'name': 'Item',
         'slot_usage': {'alternateOf': {'description': 'An item holding the same data '
                                                       'in another form, such as a '
                                                       're-compressed or re-packaged '
                                                       'copy. An exact copy needs no '
                                                       'link: it shares its '
                                                       'descriptors',
                                        'name': 'alternateOf',
                                        'range': 'Item'},
                        'atLocation': {'description': 'Where this copy of the data can '
                                                      'be found. Set on a root item '
                                                      'only; the address of any other '
                                                      "item is the root's locator "
                                                      'followed by the names along '
                                                      'isPartOf',
                                       'name': 'atLocation',
                                       'range': 'StorageLocation'},
                        'hadPrimarySource': {'description': 'The authoritative '
                                                            "original this item's data "
                                                            'was taken from',
                                             'name': 'hadPrimarySource',
                                             'range': 'Item'},
                        'isPartOf': {'description': 'The parent item, for example the '
                                                    'directory containing a file',
                                     'name': 'isPartOf',
                                     'range': 'Item'},
                        'label': {'description': 'The name of the item within its '
                                                 'parent, never a path. A root item is '
                                                 'named after the folder the survey '
                                                 'started from',
                                  'name': 'label',
                                  'required': True},
                        'wasDerivedFrom': {'description': 'Items this item was '
                                                          'computed from, such as by '
                                                          'filtering, cleaning or '
                                                          'joining',
                                           'name': 'wasDerivedFrom',
                                           'range': 'Item'},
                        'wasRevisionOf': {'description': 'The earlier versions this '
                                                         'item revises, when records '
                                                         'were added, corrected or '
                                                         'removed',
                                          'name': 'wasRevisionOf',
                                          'range': 'Item'}},
         'slots': ['isPartOf',
                   'itemKind',
                   'atLocation',
                   'alternateOf',
                   'wasRevisionOf',
                   'wasDerivedFrom',
                   'hadPrimarySource']})

    isPartOf: Optional[str] = Field(default=None, description="""The parent item, for example the directory containing a file""", json_schema_extra = { "linkml_meta": {'description': 'The parent item, for example the directory containing a file',
         'domain_of': ['Location', 'Item'],
         'from_schema': 'https://w3id.org/crystalia',
         'multivalued': False,
         'name': 'isPartOf',
         'owner': 'Item',
         'range': 'Item',
         'required': False,
         'slot_uri': 'dct:isPartOf'} })
    itemKind: Optional[ItemKind] = Field(default=None, description="""Whether the item is a file or a directory. Optional so older catalogs stay valid; a directory with no rollup descriptor must set it.""", json_schema_extra = { "linkml_meta": {'description': 'Whether the item is a file or a directory. Optional so older '
                        'catalogs stay valid; a directory with no rollup descriptor '
                        'must set it.',
         'domain_of': ['Item'],
         'from_schema': 'https://w3id.org/crystalia',
         'multivalued': False,
         'name': 'itemKind',
         'owner': 'Item',
         'range': 'ItemKind',
         'required': False,
         'slot_uri': 'crys:itemKind'} })
    atLocation: Optional[str] = Field(default=None, description="""Where this copy of the data can be found. Set on a root item only; the address of any other item is the root's locator followed by the names along isPartOf""", json_schema_extra = { "linkml_meta": {'description': 'Where this copy of the data can be found. Set on a root item '
                        "only; the address of any other item is the root's locator "
                        'followed by the names along isPartOf',
         'domain_of': ['Activity', 'Item'],
         'from_schema': 'https://w3id.org/crystalia',
         'name': 'atLocation',
         'owner': 'Item',
         'range': 'StorageLocation',
         'slot_uri': 'prov:atLocation'} })
    alternateOf: Optional[list[str]] = Field(default=None, description="""An item holding the same data in another form, such as a re-compressed or re-packaged copy. An exact copy needs no link: it shares its descriptors""", json_schema_extra = { "linkml_meta": {'description': 'An item holding the same data in another form, such as a '
                        're-compressed or re-packaged copy. An exact copy needs no '
                        'link: it shares its descriptors',
         'domain_of': ['Item'],
         'from_schema': 'https://w3id.org/crystalia',
         'multivalued': True,
         'name': 'alternateOf',
         'owner': 'Item',
         'range': 'Item',
         'slot_uri': 'prov:alternateOf'} })
    wasRevisionOf: Optional[list[str]] = Field(default=None, description="""The earlier versions this item revises, when records were added, corrected or removed""", json_schema_extra = { "linkml_meta": {'description': 'The earlier versions this item revises, when records were '
                        'added, corrected or removed',
         'domain_of': ['SoftwareAgent', 'Item'],
         'from_schema': 'https://w3id.org/crystalia',
         'is_a': 'wasDerivedFrom',
         'multivalued': True,
         'name': 'wasRevisionOf',
         'owner': 'Item',
         'range': 'Item',
         'slot_uri': 'prov:wasRevisionOf'} })
    wasDerivedFrom: Optional[list[str]] = Field(default=None, description="""Items this item was computed from, such as by filtering, cleaning or joining""", json_schema_extra = { "linkml_meta": {'description': 'Items this item was computed from, such as by filtering, '
                        'cleaning or joining',
         'domain_of': ['Item', 'Catalog'],
         'from_schema': 'https://w3id.org/crystalia',
         'multivalued': True,
         'name': 'wasDerivedFrom',
         'owner': 'Item',
         'range': 'Item',
         'slot_uri': 'prov:wasDerivedFrom'} })
    hadPrimarySource: Optional[list[str]] = Field(default=None, description="""The authoritative original this item's data was taken from""", json_schema_extra = { "linkml_meta": {'description': "The authoritative original this item's data was taken from",
         'domain_of': ['Item'],
         'from_schema': 'https://w3id.org/crystalia',
         'is_a': 'wasDerivedFrom',
         'multivalued': True,
         'name': 'hadPrimarySource',
         'owner': 'Item',
         'range': 'Item',
         'slot_uri': 'prov:hadPrimarySource'} })
    hasDescriptor: Optional[list[str]] = Field(default=None, description="""The descriptors associated with an item, or the child descriptors of a composite descriptor""", json_schema_extra = { "linkml_meta": {'description': 'The descriptors associated with an item, or the child '
                        'descriptors of a composite descriptor',
         'domain_of': ['DescribableEntity'],
         'from_schema': 'https://w3id.org/crystalia',
         'multivalued': True,
         'name': 'hasDescriptor',
         'owner': 'Item',
         'range': 'Descriptor',
         'slot_uri': 'crys:hasDescriptor'} })
    id: str = Field(default=..., description="""A unique identifier""", json_schema_extra = { "linkml_meta": {'description': 'A unique identifier',
         'domain_of': ['Thing'],
         'from_schema': 'https://w3id.org/crystalia/base',
         'identifier': True,
         'name': 'id',
         'owner': 'Item',
         'range': 'uriorcurie',
         'required': True} })
    label: str = Field(default=..., description="""The name of the item within its parent, never a path. A root item is named after the folder the survey started from""", json_schema_extra = { "linkml_meta": {'description': 'The name of the item within its parent, never a path. A root '
                        'item is named after the folder the survey started from',
         'domain_of': ['Thing'],
         'from_schema': 'https://w3id.org/crystalia',
         'name': 'label',
         'owner': 'Item',
         'range': 'string',
         'required': True,
         'slot_uri': 'rdfs:label'} })
    comment: Optional[str] = Field(default=None, description="""A free-text description""", json_schema_extra = { "linkml_meta": {'description': 'A free-text description',
         'domain_of': ['Thing'],
         'from_schema': 'https://w3id.org/crystalia/base',
         'name': 'comment',
         'owner': 'Item',
         'range': 'string',
         'required': False,
         'slot_uri': 'rdfs:comment'} })


class Descriptor(DescribableEntity):
    """
    A content-addressed descriptor for the whole or part of an item or another descriptor. Its id is minted by the canonical encoder from its type, its intrinsic fields and its child descriptor ids; coverage is not stored.
    """
    linkml_meta: ClassVar[LinkMLMeta] = LinkMLMeta({'class_uri': 'crys:Descriptor',
         'description': 'A content-addressed descriptor for the whole or part of an '
                        'item or another descriptor. Its id is minted by the canonical '
                        'encoder from its type, its intrinsic fields and its child '
                        'descriptor ids; coverage is not stored.',
         'from_schema': 'https://w3id.org/crystalia',
         'is_a': 'DescribableEntity',
         'name': 'Descriptor',
         'slot_usage': {'value': {'description': 'The value of the descriptor',
                                  'name': 'value',
                                  'required': True}},
         'slots': ['hasType',
                   'value',
                   'offset',
                   'length',
                   'total',
                   'assertedCoverage',
                   'producedByMethod']})

    hasType: str = Field(default=..., description="""The type of the descriptor (a `cryd:desc-type/<name>` IRI resolved by the type registry)""", json_schema_extra = { "linkml_meta": {'description': 'The type of the descriptor (a `cryd:desc-type/<name>` IRI '
                        'resolved by the type registry)',
         'domain_of': ['Descriptor'],
         'from_schema': 'https://w3id.org/crystalia',
         'multivalued': False,
         'name': 'hasType',
         'owner': 'Descriptor',
         'range': 'uriorcurie',
         'required': True,
         'slot_uri': 'crys:hasType'} })
    value: str = Field(default=..., description="""The value of the descriptor""", json_schema_extra = { "linkml_meta": {'description': 'The value of the descriptor',
         'domain_of': ['Descriptor'],
         'from_schema': 'https://w3id.org/crystalia',
         'name': 'value',
         'owner': 'Descriptor',
         'range': 'string',
         'required': True,
         'slot_uri': 'prov:value'} })
    offset: Optional[int] = Field(default=None, description="""The starting byte offset of a positional descriptor. Permitted only on positional descriptors; part of their identity.""", ge=0, json_schema_extra = { "linkml_meta": {'description': 'The starting byte offset of a positional descriptor. '
                        'Permitted only on positional descriptors; part of their '
                        'identity.',
         'domain_of': ['Descriptor'],
         'from_schema': 'https://w3id.org/crystalia',
         'minimum_value': 0,
         'multivalued': False,
         'name': 'offset',
         'owner': 'Descriptor',
         'range': 'integer',
         'required': False,
         'slot_uri': 'crys:offset',
         'unit': {'ucum_code': 'byte'}} })
    length: Optional[int] = Field(default=None, description="""The number of bytes hashed. Required on hash descriptors and part of their identity; absent on all other descriptors.""", ge=0, json_schema_extra = { "linkml_meta": {'description': 'The number of bytes hashed. Required on hash descriptors and '
                        'part of their identity; absent on all other descriptors.',
         'domain_of': ['Descriptor'],
         'from_schema': 'https://w3id.org/crystalia',
         'minimum_value': 0,
         'multivalued': False,
         'name': 'length',
         'owner': 'Descriptor',
         'range': 'integer',
         'required': False,
         'slot_uri': 'crys:length',
         'unit': {'ucum_code': 'byte'}} })
    total: Optional[int] = Field(default=None, description="""The number of parts expected by a region/stream composite. Required on region composites, forbidden everywhere else (folder rollups are complete by construction and carry no total).""", ge=1, json_schema_extra = { "linkml_meta": {'description': 'The number of parts expected by a region/stream composite. '
                        'Required on region composites, forbidden everywhere else '
                        '(folder rollups are complete by construction and carry no '
                        'total).',
         'domain_of': ['Descriptor'],
         'from_schema': 'https://w3id.org/crystalia',
         'minimum_value': 1,
         'multivalued': False,
         'name': 'total',
         'owner': 'Descriptor',
         'range': 'integer',
         'required': False,
         'slot_uri': 'crys:total'} })
    assertedCoverage: Optional[float] = Field(default=None, description="""Coverage asserted by an opaque producer, in [0, 1]. Used only by the `asserted` descriptor type; every other type's coverage is computed.""", ge=0, le=1, json_schema_extra = { "linkml_meta": {'description': 'Coverage asserted by an opaque producer, in [0, 1]. Used only '
                        "by the `asserted` descriptor type; every other type's "
                        'coverage is computed.',
         'domain_of': ['Descriptor'],
         'from_schema': 'https://w3id.org/crystalia',
         'maximum_value': 1,
         'minimum_value': 0,
         'multivalued': False,
         'name': 'assertedCoverage',
         'owner': 'Descriptor',
         'range': 'float',
         'required': False,
         'slot_uri': 'crys:assertedCoverage'} })
    producedByMethod: Optional[list[str]] = Field(default=None, description="""The methods that produced this descriptor. Not part of the descriptor's identity: every method that derives the same content adds itself here.""", json_schema_extra = { "linkml_meta": {'description': 'The methods that produced this descriptor. Not part of the '
                        "descriptor's identity: every method that derives the same "
                        'content adds itself here.',
         'domain_of': ['Descriptor'],
         'from_schema': 'https://w3id.org/crystalia',
         'multivalued': True,
         'name': 'producedByMethod',
         'owner': 'Descriptor',
         'range': 'Method',
         'required': False,
         'slot_uri': 'crys:producedByMethod'} })
    hasDescriptor: Optional[list[str]] = Field(default=None, description="""The descriptors associated with an item, or the child descriptors of a composite descriptor""", json_schema_extra = { "linkml_meta": {'description': 'The descriptors associated with an item, or the child '
                        'descriptors of a composite descriptor',
         'domain_of': ['DescribableEntity'],
         'from_schema': 'https://w3id.org/crystalia',
         'multivalued': True,
         'name': 'hasDescriptor',
         'owner': 'Descriptor',
         'range': 'Descriptor',
         'slot_uri': 'crys:hasDescriptor'} })
    id: str = Field(default=..., description="""A unique identifier""", json_schema_extra = { "linkml_meta": {'description': 'A unique identifier',
         'domain_of': ['Thing'],
         'from_schema': 'https://w3id.org/crystalia/base',
         'identifier': True,
         'name': 'id',
         'owner': 'Descriptor',
         'range': 'uriorcurie',
         'required': True} })
    label: Optional[str] = Field(default=None, description="""A human-readable label""", json_schema_extra = { "linkml_meta": {'description': 'A human-readable label',
         'domain_of': ['Thing'],
         'from_schema': 'https://w3id.org/crystalia/base',
         'name': 'label',
         'owner': 'Descriptor',
         'range': 'string',
         'required': False,
         'slot_uri': 'rdfs:label'} })
    comment: Optional[str] = Field(default=None, description="""A free-text description""", json_schema_extra = { "linkml_meta": {'description': 'A free-text description',
         'domain_of': ['Thing'],
         'from_schema': 'https://w3id.org/crystalia/base',
         'name': 'comment',
         'owner': 'Descriptor',
         'range': 'string',
         'required': False,
         'slot_uri': 'rdfs:comment'} })


class Method(Plan):
    """
    A method used to generate descriptors. Content-addressed: one node per (name, canonical parameter set), reused across surveys.
    """
    linkml_meta: ClassVar[LinkMLMeta] = LinkMLMeta({'class_uri': 'crys:Method',
         'description': 'A method used to generate descriptors. Content-addressed: one '
                        'node per (name, canonical parameter set), reused across '
                        'surveys.',
         'from_schema': 'https://w3id.org/crystalia',
         'is_a': 'Plan',
         'name': 'Method',
         'slot_usage': {'comment': {'description': 'What the method computes',
                                    'name': 'comment'},
                        'label': {'description': 'The name of the method',
                                  'name': 'label',
                                  'required': True}},
         'slots': ['parameters']})

    parameters: Optional[str] = Field(default=None, description="""The canonical parameter string of a method (sorted, length-prefixed `key=len:value` lines). Part of the method's content address.""", json_schema_extra = { "linkml_meta": {'description': 'The canonical parameter string of a method (sorted, '
                        "length-prefixed `key=len:value` lines). Part of the method's "
                        'content address.',
         'domain_of': ['Method'],
         'from_schema': 'https://w3id.org/crystalia',
         'multivalued': False,
         'name': 'parameters',
         'owner': 'Method',
         'range': 'string',
         'required': False,
         'slot_uri': 'crys:parameters'} })
    id: str = Field(default=..., description="""A unique identifier""", json_schema_extra = { "linkml_meta": {'description': 'A unique identifier',
         'domain_of': ['Thing'],
         'from_schema': 'https://w3id.org/crystalia/base',
         'identifier': True,
         'name': 'id',
         'owner': 'Method',
         'range': 'uriorcurie',
         'required': True} })
    label: str = Field(default=..., description="""The name of the method""", json_schema_extra = { "linkml_meta": {'description': 'The name of the method',
         'domain_of': ['Thing'],
         'from_schema': 'https://w3id.org/crystalia',
         'name': 'label',
         'owner': 'Method',
         'range': 'string',
         'required': True,
         'slot_uri': 'rdfs:label'} })
    comment: Optional[str] = Field(default=None, description="""What the method computes""", json_schema_extra = { "linkml_meta": {'description': 'What the method computes',
         'domain_of': ['Thing'],
         'from_schema': 'https://w3id.org/crystalia',
         'name': 'comment',
         'owner': 'Method',
         'range': 'string',
         'required': False,
         'slot_uri': 'rdfs:comment'} })


class Survey(Activity):
    """
    One run of the collector: when and where it ran, which collector and operator ran it, which methods it used and which root items it scanned.
    """
    linkml_meta: ClassVar[LinkMLMeta] = LinkMLMeta({'class_uri': 'crys:Survey',
         'description': 'One run of the collector: when and where it ran, which '
                        'collector and operator ran it, which methods it used and '
                        'which root items it scanned.',
         'from_schema': 'https://w3id.org/crystalia',
         'is_a': 'Activity',
         'name': 'Survey',
         'slot_usage': {'atLocation': {'description': 'The host the survey ran on',
                                       'name': 'atLocation',
                                       'range': 'Host'},
                        'label': {'description': 'A short name for the survey, by '
                                                 'default its root items and start '
                                                 'time',
                                  'name': 'label',
                                  'required': True},
                        'qualifiedAssociation': {'description': 'One association per '
                                                                'method, pairing the '
                                                                'collector with the '
                                                                'method it followed',
                                                 'name': 'qualifiedAssociation'},
                        'wasAssociatedWith': {'description': 'The collector that ran '
                                                             'the survey and the '
                                                             'operator who started it',
                                              'name': 'wasAssociatedWith'}},
         'slots': ['usesMethod', 'usesRoot', 'cliOptions', 'runtimePlatform']})

    usesMethod: Optional[list[str]] = Field(default=None, description="""The methods used by the survey""", json_schema_extra = { "linkml_meta": {'description': 'The methods used by the survey',
         'domain_of': ['Survey'],
         'from_schema': 'https://w3id.org/crystalia',
         'is_a': 'used',
         'multivalued': True,
         'name': 'usesMethod',
         'owner': 'Survey',
         'range': 'Method',
         'related_mappings': ['prov:hadPlan'],
         'required': False,
         'slot_uri': 'crys:usesMethod'} })
    usesRoot: Optional[list[str]] = Field(default=None, description="""The root items the survey scanned, one per source root""", json_schema_extra = { "linkml_meta": {'description': 'The root items the survey scanned, one per source root',
         'domain_of': ['Survey'],
         'from_schema': 'https://w3id.org/crystalia',
         'is_a': 'used',
         'multivalued': True,
         'name': 'usesRoot',
         'owner': 'Survey',
         'range': 'Item',
         'required': False,
         'slot_uri': 'crys:usesRoot'} })
    cliOptions: Optional[str] = Field(default=None, description="""The resolved invocation options the survey ran with, after defaults (e.g. methods, exclude, workers, format)""", json_schema_extra = { "linkml_meta": {'description': 'The resolved invocation options the survey ran with, after '
                        'defaults (e.g. methods, exclude, workers, format)',
         'domain_of': ['Survey'],
         'from_schema': 'https://w3id.org/crystalia',
         'multivalued': False,
         'name': 'cliOptions',
         'owner': 'Survey',
         'range': 'string',
         'required': False,
         'slot_uri': 'crys:cliOptions'} })
    runtimePlatform: Optional[str] = Field(default=None, description="""The runtime a piece of software ran on, such as an interpreter and its version""", json_schema_extra = { "linkml_meta": {'description': 'The runtime a piece of software ran on, such as an '
                        'interpreter and its version',
         'domain_of': ['Survey'],
         'from_schema': 'http://schema.org',
         'multivalued': False,
         'name': 'runtimePlatform',
         'owner': 'Survey',
         'range': 'string',
         'required': False,
         'slot_uri': 'schema:runtimePlatform'} })
    startedAtTime: Optional[datetime ] = Field(default=None, description="""When an activity started""", json_schema_extra = { "linkml_meta": {'description': 'When an activity started',
         'domain_of': ['Activity'],
         'from_schema': 'http://www.w3.org/ns/prov',
         'name': 'startedAtTime',
         'owner': 'Survey',
         'range': 'datetime',
         'slot_uri': 'prov:startedAtTime'} })
    endedAtTime: Optional[datetime ] = Field(default=None, description="""When an activity ended""", json_schema_extra = { "linkml_meta": {'description': 'When an activity ended',
         'domain_of': ['Activity'],
         'from_schema': 'http://www.w3.org/ns/prov',
         'name': 'endedAtTime',
         'owner': 'Survey',
         'range': 'datetime',
         'slot_uri': 'prov:endedAtTime'} })
    wasAssociatedWith: Optional[list[str]] = Field(default=None, description="""The collector that ran the survey and the operator who started it""", json_schema_extra = { "linkml_meta": {'description': 'The collector that ran the survey and the operator who '
                        'started it',
         'domain_of': ['Activity'],
         'from_schema': 'https://w3id.org/crystalia',
         'multivalued': True,
         'name': 'wasAssociatedWith',
         'owner': 'Survey',
         'range': 'Agent',
         'slot_uri': 'prov:wasAssociatedWith'} })
    qualifiedAssociation: Optional[list[str]] = Field(default=None, description="""One association per method, pairing the collector with the method it followed""", json_schema_extra = { "linkml_meta": {'description': 'One association per method, pairing the collector with the '
                        'method it followed',
         'domain_of': ['Activity'],
         'from_schema': 'https://w3id.org/crystalia',
         'multivalued': True,
         'name': 'qualifiedAssociation',
         'owner': 'Survey',
         'range': 'Association',
         'slot_uri': 'prov:qualifiedAssociation'} })
    atLocation: Optional[str] = Field(default=None, description="""The host the survey ran on""", json_schema_extra = { "linkml_meta": {'description': 'The host the survey ran on',
         'domain_of': ['Activity', 'Item'],
         'from_schema': 'https://w3id.org/crystalia',
         'name': 'atLocation',
         'owner': 'Survey',
         'range': 'Host',
         'slot_uri': 'prov:atLocation'} })
    id: str = Field(default=..., description="""A unique identifier""", json_schema_extra = { "linkml_meta": {'description': 'A unique identifier',
         'domain_of': ['Thing'],
         'from_schema': 'https://w3id.org/crystalia/base',
         'identifier': True,
         'name': 'id',
         'owner': 'Survey',
         'range': 'uriorcurie',
         'required': True} })
    label: str = Field(default=..., description="""A short name for the survey, by default its root items and start time""", json_schema_extra = { "linkml_meta": {'description': 'A short name for the survey, by default its root items and '
                        'start time',
         'domain_of': ['Thing'],
         'from_schema': 'https://w3id.org/crystalia',
         'name': 'label',
         'owner': 'Survey',
         'range': 'string',
         'required': True,
         'slot_uri': 'rdfs:label'} })
    comment: Optional[str] = Field(default=None, description="""A free-text description""", json_schema_extra = { "linkml_meta": {'description': 'A free-text description',
         'domain_of': ['Thing'],
         'from_schema': 'https://w3id.org/crystalia/base',
         'name': 'comment',
         'owner': 'Survey',
         'range': 'string',
         'required': False,
         'slot_uri': 'rdfs:comment'} })


class Catalog(Collection):
    """
    What a survey wrote: the root items it scanned and everything reached from them. A merged catalog is derived from the catalogs it combines.
    """
    linkml_meta: ClassVar[LinkMLMeta] = LinkMLMeta({'class_uri': 'crys:Catalog',
         'description': 'What a survey wrote: the root items it scanned and everything '
                        'reached from them. A merged catalog is derived from the '
                        'catalogs it combines.',
         'from_schema': 'https://w3id.org/crystalia',
         'is_a': 'Collection',
         'name': 'Catalog',
         'slot_usage': {'conformsTo': {'description': 'The version of the Crystalia '
                                                      'data model the catalog was '
                                                      'written with, as '
                                                      'https://w3id.org/crystalia/schema/<version>',
                                       'name': 'conformsTo'},
                        'identifier': {'description': 'External identifiers of the '
                                                      'dataset, such as a DOI or an '
                                                      'accession number',
                                       'name': 'identifier'},
                        'label': {'description': 'A display name for the catalog, by '
                                                 'default the labels of its root items',
                                  'name': 'label',
                                  'required': True},
                        'license': {'description': 'The URI of the licence the dataset '
                                                   'is under, for example '
                                                   'https://spdx.org/licenses/CC-BY-4.0',
                                    'name': 'license'},
                        'wasDerivedFrom': {'description': 'The catalogs a merged '
                                                          'catalog combines. Relations '
                                                          'between the datasets '
                                                          'themselves go on their root '
                                                          'items',
                                           'name': 'wasDerivedFrom',
                                           'range': 'Catalog'},
                        'wasGeneratedBy': {'description': 'The survey that wrote the '
                                                          'catalog. Set on every '
                                                          'catalog a survey writes; a '
                                                          'merged catalog names its '
                                                          'sources with wasDerivedFrom',
                                           'name': 'wasGeneratedBy',
                                           'range': 'Survey'}},
         'slots': ['wasGeneratedBy',
                   'wasDerivedFrom',
                   'hasRoot',
                   'itemCount',
                   'descriptorCount',
                   'identifier',
                   'license',
                   'conformsTo']})

    wasGeneratedBy: Optional[str] = Field(default=None, description="""The survey that wrote the catalog. Set on every catalog a survey writes; a merged catalog names its sources with wasDerivedFrom""", json_schema_extra = { "linkml_meta": {'description': 'The survey that wrote the catalog. Set on every catalog a '
                        'survey writes; a merged catalog names its sources with '
                        'wasDerivedFrom',
         'domain_of': ['Catalog'],
         'from_schema': 'https://w3id.org/crystalia',
         'name': 'wasGeneratedBy',
         'owner': 'Catalog',
         'range': 'Survey',
         'slot_uri': 'prov:wasGeneratedBy'} })
    wasDerivedFrom: Optional[list[str]] = Field(default=None, description="""The catalogs a merged catalog combines. Relations between the datasets themselves go on their root items""", json_schema_extra = { "linkml_meta": {'description': 'The catalogs a merged catalog combines. Relations between the '
                        'datasets themselves go on their root items',
         'domain_of': ['Item', 'Catalog'],
         'from_schema': 'https://w3id.org/crystalia',
         'multivalued': True,
         'name': 'wasDerivedFrom',
         'owner': 'Catalog',
         'range': 'Catalog',
         'slot_uri': 'prov:wasDerivedFrom'} })
    hasRoot: Optional[list[str]] = Field(default=None, description="""The root items of the catalog, one directory item per source root. Every other item is reached from a root through isPartOf.""", json_schema_extra = { "linkml_meta": {'description': 'The root items of the catalog, one directory item per source '
                        'root. Every other item is reached from a root through '
                        'isPartOf.',
         'domain_of': ['Catalog'],
         'from_schema': 'https://w3id.org/crystalia',
         'is_a': 'hadMember',
         'multivalued': True,
         'name': 'hasRoot',
         'owner': 'Catalog',
         'range': 'Item',
         'required': False,
         'slot_uri': 'crys:hasRoot'} })
    itemCount: Optional[int] = Field(default=None, description="""The number of items in the catalog, files and directories together""", ge=0, json_schema_extra = { "linkml_meta": {'description': 'The number of items in the catalog, files and directories '
                        'together',
         'domain_of': ['Catalog'],
         'from_schema': 'https://w3id.org/crystalia',
         'minimum_value': 0,
         'multivalued': False,
         'name': 'itemCount',
         'owner': 'Catalog',
         'range': 'integer',
         'required': False,
         'slot_uri': 'crys:itemCount'} })
    descriptorCount: Optional[int] = Field(default=None, description="""The number of distinct descriptors in the catalog, child descriptors included""", ge=0, json_schema_extra = { "linkml_meta": {'description': 'The number of distinct descriptors in the catalog, child '
                        'descriptors included',
         'domain_of': ['Catalog'],
         'from_schema': 'https://w3id.org/crystalia',
         'minimum_value': 0,
         'multivalued': False,
         'name': 'descriptorCount',
         'owner': 'Catalog',
         'range': 'integer',
         'required': False,
         'slot_uri': 'crys:descriptorCount'} })
    identifier: Optional[list[str]] = Field(default=None, description="""External identifiers of the dataset, such as a DOI or an accession number""", json_schema_extra = { "linkml_meta": {'description': 'External identifiers of the dataset, such as a DOI or an '
                        'accession number',
         'domain_of': ['SoftwareAgent', 'Catalog'],
         'from_schema': 'https://w3id.org/crystalia',
         'multivalued': True,
         'name': 'identifier',
         'owner': 'Catalog',
         'range': 'string',
         'required': False,
         'slot_uri': 'dct:identifier'} })
    license: Optional[str] = Field(default=None, description="""The URI of the licence the dataset is under, for example https://spdx.org/licenses/CC-BY-4.0""", json_schema_extra = { "linkml_meta": {'description': 'The URI of the licence the dataset is under, for example '
                        'https://spdx.org/licenses/CC-BY-4.0',
         'domain_of': ['Catalog'],
         'from_schema': 'https://w3id.org/crystalia',
         'multivalued': False,
         'name': 'license',
         'owner': 'Catalog',
         'range': 'uri',
         'required': False,
         'slot_uri': 'dct:license'} })
    conformsTo: Optional[str] = Field(default=None, description="""The version of the Crystalia data model the catalog was written with, as https://w3id.org/crystalia/schema/<version>""", json_schema_extra = { "linkml_meta": {'description': 'The version of the Crystalia data model the catalog was '
                        'written with, as https://w3id.org/crystalia/schema/<version>',
         'domain_of': ['Catalog'],
         'from_schema': 'https://w3id.org/crystalia',
         'multivalued': False,
         'name': 'conformsTo',
         'owner': 'Catalog',
         'range': 'uri',
         'required': False,
         'slot_uri': 'dct:conformsTo'} })
    id: str = Field(default=..., description="""A unique identifier""", json_schema_extra = { "linkml_meta": {'description': 'A unique identifier',
         'domain_of': ['Thing'],
         'from_schema': 'https://w3id.org/crystalia/base',
         'identifier': True,
         'name': 'id',
         'owner': 'Catalog',
         'range': 'uriorcurie',
         'required': True} })
    label: str = Field(default=..., description="""A display name for the catalog, by default the labels of its root items""", json_schema_extra = { "linkml_meta": {'description': 'A display name for the catalog, by default the labels of its '
                        'root items',
         'domain_of': ['Thing'],
         'from_schema': 'https://w3id.org/crystalia',
         'name': 'label',
         'owner': 'Catalog',
         'range': 'string',
         'required': True,
         'slot_uri': 'rdfs:label'} })
    comment: Optional[str] = Field(default=None, description="""A free-text description""", json_schema_extra = { "linkml_meta": {'description': 'A free-text description',
         'domain_of': ['Thing'],
         'from_schema': 'https://w3id.org/crystalia/base',
         'name': 'comment',
         'owner': 'Catalog',
         'range': 'string',
         'required': False,
         'slot_uri': 'rdfs:comment'} })


class Host(Location):
    """
    A machine, named by its hostname: where a survey ran, or where a storage location lives. Content-addressed: one node per hostname.
    """
    linkml_meta: ClassVar[LinkMLMeta] = LinkMLMeta({'class_uri': 'crys:Host',
         'description': 'A machine, named by its hostname: where a survey ran, or '
                        'where a storage location lives. Content-addressed: one node '
                        'per hostname.',
         'from_schema': 'https://w3id.org/crystalia',
         'is_a': 'Location',
         'name': 'Host',
         'slots': ['operatingSystem']})

    operatingSystem: Optional[str] = Field(default=None, description="""An operating system and its version""", json_schema_extra = { "linkml_meta": {'description': 'An operating system and its version',
         'domain_of': ['Host'],
         'from_schema': 'http://schema.org',
         'multivalued': False,
         'name': 'operatingSystem',
         'owner': 'Host',
         'range': 'string',
         'required': False,
         'slot_uri': 'schema:operatingSystem'} })
    locator: Optional[str] = Field(default=None, description="""The full address of a place as a URI, with scheme and authority, for example file://host/data/minerals, s3://bucket/prefix/ or https://host/path/. A local path carries its hostname, so the same path on two machines is two locators.""", json_schema_extra = { "linkml_meta": {'description': 'The full address of a place as a URI, with scheme and '
                        'authority, for example file://host/data/minerals, '
                        's3://bucket/prefix/ or https://host/path/. A local path '
                        'carries its hostname, so the same path on two machines is two '
                        'locators.',
         'domain_of': ['Location'],
         'from_schema': 'https://w3id.org/crystalia/base',
         'multivalued': False,
         'name': 'locator',
         'owner': 'Host',
         'range': 'uri',
         'required': False,
         'slot_uri': 'crys:locator'} })
    isPartOf: Optional[str] = Field(default=None, description="""A larger place that contains this one, such as the bucket of a prefix or the site of a host""", json_schema_extra = { "linkml_meta": {'description': 'A larger place that contains this one, such as the bucket of '
                        'a prefix or the site of a host',
         'domain_of': ['Location', 'Item'],
         'from_schema': 'http://www.w3.org/ns/prov',
         'multivalued': False,
         'name': 'isPartOf',
         'owner': 'Host',
         'range': 'Location',
         'required': False,
         'slot_uri': 'dct:isPartOf'} })
    id: str = Field(default=..., description="""A unique identifier""", json_schema_extra = { "linkml_meta": {'description': 'A unique identifier',
         'domain_of': ['Thing'],
         'from_schema': 'https://w3id.org/crystalia/base',
         'identifier': True,
         'name': 'id',
         'owner': 'Host',
         'range': 'uriorcurie',
         'required': True} })
    label: str = Field(default=..., description="""A human-readable label""", json_schema_extra = { "linkml_meta": {'description': 'A human-readable label',
         'domain_of': ['Thing'],
         'from_schema': 'http://www.w3.org/ns/prov',
         'name': 'label',
         'owner': 'Host',
         'range': 'string',
         'required': True,
         'slot_uri': 'rdfs:label'} })
    comment: Optional[str] = Field(default=None, description="""A free-text description""", json_schema_extra = { "linkml_meta": {'description': 'A free-text description',
         'domain_of': ['Thing'],
         'from_schema': 'https://w3id.org/crystalia/base',
         'name': 'comment',
         'owner': 'Host',
         'range': 'string',
         'required': False,
         'slot_uri': 'rdfs:comment'} })


class StorageLocation(Location):
    """
    The absolute address of one copy of a dataset. Content-addressed: one node per locator. The same data at two addresses is two storage locations whose root items share their descriptors.
    """
    linkml_meta: ClassVar[LinkMLMeta] = LinkMLMeta({'class_uri': 'crys:StorageLocation',
         'description': 'The absolute address of one copy of a dataset. '
                        'Content-addressed: one node per locator. The same data at two '
                        'addresses is two storage locations whose root items share '
                        'their descriptors.',
         'from_schema': 'https://w3id.org/crystalia',
         'is_a': 'Location',
         'name': 'StorageLocation',
         'slot_usage': {'label': {'description': 'A short display name, by default the '
                                                 'locator',
                                  'name': 'label'},
                        'locator': {'name': 'locator', 'required': True}},
         'slots': ['onHost']})

    onHost: Optional[str] = Field(default=None, description="""The host a storage location lives on. Set for a local or mounted path; left out for an address that names no machine, such as a bucket.""", json_schema_extra = { "linkml_meta": {'description': 'The host a storage location lives on. Set for a local or '
                        'mounted path; left out for an address that names no machine, '
                        'such as a bucket.',
         'domain_of': ['StorageLocation'],
         'from_schema': 'https://w3id.org/crystalia',
         'multivalued': False,
         'name': 'onHost',
         'owner': 'StorageLocation',
         'range': 'Host',
         'required': False,
         'slot_uri': 'crys:onHost'} })
    locator: str = Field(default=..., description="""The full address of a place as a URI, with scheme and authority, for example file://host/data/minerals, s3://bucket/prefix/ or https://host/path/. A local path carries its hostname, so the same path on two machines is two locators.""", json_schema_extra = { "linkml_meta": {'description': 'The full address of a place as a URI, with scheme and '
                        'authority, for example file://host/data/minerals, '
                        's3://bucket/prefix/ or https://host/path/. A local path '
                        'carries its hostname, so the same path on two machines is two '
                        'locators.',
         'domain_of': ['Location'],
         'from_schema': 'https://w3id.org/crystalia',
         'multivalued': False,
         'name': 'locator',
         'owner': 'StorageLocation',
         'range': 'uri',
         'required': True,
         'slot_uri': 'crys:locator'} })
    isPartOf: Optional[str] = Field(default=None, description="""A larger place that contains this one, such as the bucket of a prefix or the site of a host""", json_schema_extra = { "linkml_meta": {'description': 'A larger place that contains this one, such as the bucket of '
                        'a prefix or the site of a host',
         'domain_of': ['Location', 'Item'],
         'from_schema': 'http://www.w3.org/ns/prov',
         'multivalued': False,
         'name': 'isPartOf',
         'owner': 'StorageLocation',
         'range': 'Location',
         'required': False,
         'slot_uri': 'dct:isPartOf'} })
    id: str = Field(default=..., description="""A unique identifier""", json_schema_extra = { "linkml_meta": {'description': 'A unique identifier',
         'domain_of': ['Thing'],
         'from_schema': 'https://w3id.org/crystalia/base',
         'identifier': True,
         'name': 'id',
         'owner': 'StorageLocation',
         'range': 'uriorcurie',
         'required': True} })
    label: str = Field(default=..., description="""A short display name, by default the locator""", json_schema_extra = { "linkml_meta": {'description': 'A short display name, by default the locator',
         'domain_of': ['Thing'],
         'from_schema': 'https://w3id.org/crystalia',
         'name': 'label',
         'owner': 'StorageLocation',
         'range': 'string',
         'required': True,
         'slot_uri': 'rdfs:label'} })
    comment: Optional[str] = Field(default=None, description="""A free-text description""", json_schema_extra = { "linkml_meta": {'description': 'A free-text description',
         'domain_of': ['Thing'],
         'from_schema': 'https://w3id.org/crystalia/base',
         'name': 'comment',
         'owner': 'StorageLocation',
         'range': 'string',
         'required': False,
         'slot_uri': 'rdfs:comment'} })


class Collector(SoftwareAgent):
    """
    The collector software that ran a survey. Content-addressed: one node per (name, version, build), reused across surveys.
    """
    linkml_meta: ClassVar[LinkMLMeta] = LinkMLMeta({'class_uri': 'crys:Collector',
         'description': 'The collector software that ran a survey. Content-addressed: '
                        'one node per (name, version, build), reused across surveys.',
         'from_schema': 'https://w3id.org/crystalia',
         'is_a': 'SoftwareAgent',
         'name': 'Collector'})

    softwareVersion: Optional[str] = Field(default=None, description="""The version of a piece of software""", json_schema_extra = { "linkml_meta": {'description': 'The version of a piece of software',
         'domain_of': ['SoftwareAgent'],
         'from_schema': 'http://schema.org',
         'multivalued': False,
         'name': 'softwareVersion',
         'owner': 'Collector',
         'range': 'string',
         'required': False,
         'slot_uri': 'schema:softwareVersion'} })
    identifier: Optional[list[str]] = Field(default=None, description="""The exact build: a commit id, a package URL such as pkg:pypi/name@version, or a Software Heritage id""", json_schema_extra = { "linkml_meta": {'description': 'The exact build: a commit id, a package URL such as '
                        'pkg:pypi/name@version, or a Software Heritage id',
         'domain_of': ['SoftwareAgent', 'Catalog'],
         'from_schema': 'http://www.w3.org/ns/prov',
         'multivalued': True,
         'name': 'identifier',
         'owner': 'Collector',
         'range': 'string',
         'required': False,
         'slot_uri': 'dct:identifier'} })
    codeRepository: Optional[str] = Field(default=None, description="""The URL of the repository where the source code of a piece of software is kept""", json_schema_extra = { "linkml_meta": {'description': 'The URL of the repository where the source code of a piece of '
                        'software is kept',
         'domain_of': ['SoftwareAgent'],
         'from_schema': 'http://schema.org',
         'multivalued': False,
         'name': 'codeRepository',
         'owner': 'Collector',
         'range': 'uri',
         'required': False,
         'slot_uri': 'schema:codeRepository'} })
    wasRevisionOf: Optional[list[str]] = Field(default=None, description="""The earlier release this release replaces""", json_schema_extra = { "linkml_meta": {'description': 'The earlier release this release replaces',
         'domain_of': ['SoftwareAgent', 'Item'],
         'from_schema': 'http://www.w3.org/ns/prov',
         'is_a': 'wasDerivedFrom',
         'multivalued': True,
         'name': 'wasRevisionOf',
         'owner': 'Collector',
         'range': 'SoftwareAgent',
         'slot_uri': 'prov:wasRevisionOf'} })
    actedOnBehalfOf: Optional[list[str]] = Field(default=None, description="""An agent this agent acted for and answers to""", json_schema_extra = { "linkml_meta": {'description': 'An agent this agent acted for and answers to',
         'domain_of': ['Agent'],
         'from_schema': 'http://www.w3.org/ns/prov',
         'multivalued': True,
         'name': 'actedOnBehalfOf',
         'owner': 'Collector',
         'range': 'Agent',
         'slot_uri': 'prov:actedOnBehalfOf'} })
    id: str = Field(default=..., description="""A unique identifier""", json_schema_extra = { "linkml_meta": {'description': 'A unique identifier',
         'domain_of': ['Thing'],
         'from_schema': 'https://w3id.org/crystalia/base',
         'identifier': True,
         'name': 'id',
         'owner': 'Collector',
         'range': 'uriorcurie',
         'required': True} })
    label: str = Field(default=..., description="""A human-readable label""", json_schema_extra = { "linkml_meta": {'description': 'A human-readable label',
         'domain_of': ['Thing'],
         'from_schema': 'http://www.w3.org/ns/prov',
         'name': 'label',
         'owner': 'Collector',
         'range': 'string',
         'required': True,
         'slot_uri': 'rdfs:label'} })
    comment: Optional[str] = Field(default=None, description="""A free-text description""", json_schema_extra = { "linkml_meta": {'description': 'A free-text description',
         'domain_of': ['Thing'],
         'from_schema': 'https://w3id.org/crystalia/base',
         'name': 'comment',
         'owner': 'Collector',
         'range': 'string',
         'required': False,
         'slot_uri': 'rdfs:comment'} })


# Model rebuild
# see https://pydantic-docs.helpmanual.io/usage/models/#rebuilding-a-model
Thing.model_rebuild()
Entity.model_rebuild()
Plan.model_rebuild()
Collection.model_rebuild()
Activity.model_rebuild()
Agent.model_rebuild()
Person.model_rebuild()
SoftwareAgent.model_rebuild()
Role.model_rebuild()
Association.model_rebuild()
Location.model_rebuild()
DescribableEntity.model_rebuild()
Item.model_rebuild()
Descriptor.model_rebuild()
Method.model_rebuild()
Survey.model_rebuild()
Catalog.model_rebuild()
Host.model_rebuild()
StorageLocation.model_rebuild()
Collector.model_rebuild()
