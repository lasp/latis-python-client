"""
A script to retrieve and manipulate datasets from a LaTiS instance.

This script provides functionality to retrieve the dataset in either numpy
or pandas format, and optionally download the dataset to a file.
"""

import io
import requests
import numpy as np
import pandas as pd
import xarray as xr
import urllib.parse

from typing import List, Any, Union, Optional
from requests import Response, get, post
from requests.auth import AuthBase, HTTPBasicAuth

from latis.metadata import apply_metadata, DatasetMetadata


def read_data(base_url, dataset, start_time, end_time, api_key=None,
              api_key_header="x-api-key", username=None, password=None,
              query=None, as_xarray=False) -> pd.DataFrame | xr.Dataset:
    """
    Makes a request to a LaTiS instance for data.

    Args:
        base_url (str): The base URL of a LaTiS instance. The base URL
          includes the host and the path through to ``/dap`` (for
          LaTiS 2) or ``/dap2`` (for LaTiS 3).
        dataset (str or tuple or list): One or more dataset identifiers. If given
          multiple identifiers, the datasets will be joined.
        start_time (str): The start time of the request, ISO-8601
          format.
        end_time (str): The end time (exclusive) of the request,
          ISO-8601 format.
        api_key (str, optional): If set, the API key sent with the request.
        api_key_header (str, optional): The HTTP header used to include the API
          key given by ``api_key``. Defaults to ``x-api-key``.
        username (str, optional): If set, the username used for basic auth when
          making the request.
        password (str, optional): If set, the password used for basic auth when
          making the request.
        query (str, optional): Optional additional OPeNDAP DAP2 query fragment.
          Must be URL-encoded.
        as_xarray (bool, optional): If True, return an xarray Dataset instead of a Pandas DataFrame. Defaults to False.

    Returns:
        A pandas DataFrame or xarray Dataset containing the results of the request.

    Raises:
        HTTPError: An error occurred while making the request.
        TypeError: Dataset(s) not given with an acceptable type.
        ValueError: LaTiS 2 instance used for join.
    """

    query = f"time%3E={start_time}&time%3C{end_time}{'' if query is None else '&' + query}"

    # No auth by default.
    auth = None

    if api_key is not None:
        auth = APIKeyAuth(api_key, api_key_header)
    elif username is not None and password is not None:
        auth = HTTPBasicAuth(username, password)

    # If dataset is a string, make a DAP2 query. If dataset is a list
    # or a tuple, make a join query.
    if isinstance(dataset, str):
        dataset_request_result = _make_dap2_query(base_url, dataset, query, auth)
    elif isinstance(dataset, (list, tuple)):
        if len(dataset) == 1:
            dataset_request_result = _make_dap2_query(base_url, dataset[0], query, auth)
        else:
            # Joining is only supported for LaTiS 3 instances. The
            # only way we can check whether an instance is a LaTiS 3
            # instance is to look for /dap2 and assume nobody changed
            # the defaults.
            if base_url.rstrip("/").endswith("/dap2"):
                # Construct join service URL from base URL. Assumption
                # is that we can replace /dap2 with /join.
                join_url = base_url.rstrip("/").removesuffix("/dap2") + "/join"

                dataset_request_result = _make_join_query(join_url, dataset, query, auth)
            else:
                # Probably not a LaTiS 3 instance.
                raise ValueError(
                    "Joining is only supported for LaTiS 3 instances"
                )
    else:
        raise TypeError(
            "dataset: expecting a string or list or tuple of strings"
        )

    # If something went wrong, fail here.
    dataset_request_result.raise_for_status()

    # If we're still here, assume we got CSV and make a DataFrame.
    csv = io.StringIO(dataset_request_result.text)
    rtn = pd.read_csv(csv)

    if as_xarray:
        rtn = rtn.to_xarray()
        # xarray.Dataset metadata is not yet implemented for join (multiple dataset) requests
        if isinstance(dataset, str) or (isinstance(dataset, list) and len(dataset) == 1):
            metadata = _make_dap2_metadata_query(base_url, dataset, auth)
            rtn = apply_metadata(rtn, metadata)

    return rtn


def read_catalog(base_url, depth=1, api_key=None, api_key_header="x-api-key", username=None, password=None):
    """
    Reads a LaTiS catalog from a LaTiS 3 instance at the provided base URL.

    Args:
        base_url (str): The base URL of the LaTiS instance
        depth (int or None): The depth of the catalog to return, defaults to 1
        api_key (str or None): If set, the API key to be used for making the request
        api_key_header (str): The HTTP header used to pass the API key, defaults to 'x-api-key'
        username (str or None): If set, the username to be used for making the request
        password (str or None): If set, the password to be used for making the request

    Returns:
        A JSON object containing the catalog from the LaTiS 3 instance
    """
    # No auth by default.
    auth = None

    if api_key is not None:
        auth = APIKeyAuth(api_key, api_key_header)
    elif username is not None and password is not None:
        auth = HTTPBasicAuth(username, password)

    # Request catalog
    if depth is None:
        url = base_url
    else:
        url = base_url + "?depth=" + str(depth)

    get_request = requests.get(url, auth=auth)
    get_request.raise_for_status()

    # Parse JSON catalog response
    catalog_response = get_request.json()

    return catalog_response


def _make_dap2_query(base, dataset, query, auth):
def _make_dap2_query(base, dataset, query, auth) -> Response:
    """
    Makes a DAP 2 request to a LaTiS instance for a single dataset.

    Args:
        base (str): The base URL of the LaTiS instance
        dataset (str): A dataset identifier string
        query (str): The query parameters string used to filter dataset results
        auth (HTTPBasicAuth, optional): An authentication object used to authenticate with the LaTiS server

    Returns:
        res (Response): The response from the LaTiS instance
    """

    url = f"{_join_url(base, dataset)}.csv?{query}"

    dap2_query_result = get(url, auth=auth)
    return dap2_query_result


def _make_join_query(base, datasets, query, auth) -> Response:
    """
    Makes a request to the join service of a LaTiS 3 instance (multiple datasets).

    Args:
        base (str): The base URL of the LaTiS instance
        datasets (list): A list of LaTiS 3 datasets
        query (str): The query parameters string used to filter dataset results
        auth (HTTPBasicAuth, optional): An authentication object used to authenticate with the LaTiS server

    Returns:
        res (Response): The response from the LaTiS instance
    """

    url = f"{base}?{query}"
    body = {"datasets": datasets}

    join_query_result = post(url, json=body, auth=auth)
    return join_query_result


def _make_dap2_metadata_query(base, dataset, auth) -> DatasetMetadata:
    """
    Makes a DAP 2 metadata request to a LaTiS instance.

    Args:
        base (str): The base URL of the LaTiS instance
        dataset (str): A dataset identifier string
        auth (HTTPBasicAuth, optional): An authentication object used to authenticate with the LaTiS server

    Returns:
        metadata_bundle (DatasetMetadata): Dataset metadata containing both dataset and variable-level metadata
    """

    url = f"{_joinUrl(base, dataset)}.meta"

    res = get(url, auth=auth)
    res.raise_for_status()

    dataset_metadata = DatasetMetadata.model_validate_json(res.content)
    return dataset_metadata


class APIKeyAuth(AuthBase):
    """Authentication using an API key passed in an HTTP header."""

    def __init__(self, key, header='x-api-key'):
        """
        Construct an APIKeyAuth instance.

        Args:
            key (str): The API key
            header (str): The HTTP header used to pass the API key.
              Defaults to ``x-api-key``.

        Returns:
            An APIKeyAuth instance.
        """
        self.key = key
        self.header = header

    def __call__(self, r):
        r.headers[self.header] = self.key
        return r


class LatisInstance:
    """Represents a LaTiS instance.

    This class represents a LaTiS instance with a specified base URL
    and version (indicated by latis3 attribute).

    Attributes:
        baseUrl (str): The base URL of the LaTiS instance,
            passed to the constructor.
        latis3 (bool): True if LaTiS version 3 is used, False otherwise,
            passed to the constructor.
        catalog (Catalog): Stores catalog object.

    Args:
        baseUrl (str): The base URL of the LaTiS instance.
        latis3 (bool): True if LaTiS version 3 is to be used,
            False otherwise.
    """

    def __init__(self, baseUrl: str, latis3: bool):
        self.baseUrl: str = baseUrl
        self.latis3: bool = latis3
        self._formatBaseUrl()

        self.catalog: Catalog = self._getCatalog()

    def getDataset(self, name: str,
                   projections: Optional[List[str]] = None,
                   selections: Optional[List[str]] = None,
                   operations: Optional[List[str]] = None) -> "Dataset":
        """
        Creates and returns a Dataset object.

        Args:
            name (str): LaTiS dataset name (ex: 'cls_radio_flux_f8').
            projections (list[str], optional): List of projections
                to use.
            selections (list[str], optional): List of selections to use.
            operations (list[str], optional): List of operations to apply.

        Returns:
            latis.Dataset: Dataset object
        """
        return Dataset(self, name, projections, selections, operations)

    def _formatBaseUrl(self) -> None:
        """
        Appends dap2 or dap depending on LaTiS version.
        """
        if self.latis3:
            self.baseUrl = _join_url(self.baseUrl, "dap2")
        else:
            self.baseUrl = _join_url(self.baseUrl, "dap")

    def _getCatalog(self) -> "Catalog":
        return Catalog(self)


class Catalog:
    """Catalog for a LaTiS instance.

    Attributes:
        datasets (dict of {str: str}): A dictionary mapping formatted
            dataset names to their LaTiS names.
        list (np.ndarray): List of all dataset LaTiS names in catalog.
    """

    def __init__(self, latisInstance: LatisInstance):
        """Initializes the Catalog Object.

        Populates a dictionary and list of avaiable datasets.

        Args:
            latisInstance (LatisInstance): The LaTiS instance to get
                a catalog from.
        """

        self.datasets: dict = {}
        self.list: np.ndarray[str, np.dtype[Any]]

        if latisInstance.latis3:
            js = requests.get(latisInstance.baseUrl).json()
            dataset = js['dataset']
            titles = np.array([k['title'] for k in dataset])
            self.list = np.array([k['identifier'] for k in dataset])
            for i in range(len(self.list)):
                self.datasets[titles[i]] = self.list[i]
        else:
            q = _join_url(latisInstance.baseUrl, 'catalog.csv')
            df = pd.read_csv(q)
            names = df['name']
            self.list = df['accessURL'].to_numpy()
            for i in range(len(self.list)):
                self.datasets[names[i]] = self.list[i]

    def search(self, searchTerm: str) -> "np.ndarray":
        """
        Filters the catalog by a search term.

        If the search term is an empty string or None, returns all
        datasets in the catalog.

        Args:
            searchTerm (str): The term to filter the catalog by.

        Returns:
            list: Defines a filtered list of dataset LaTiS names.
        """

        if searchTerm:
            return np.array([k for k in self.list if searchTerm in k])
        else:
            return self.list


class Dataset:
    """A class that represents a dataset from a LaTiS instance.

    Attributes:
        latisInstance (LatisInstance): The LaTiS instance object.
        name (str): The name of the dataset.
        projections (list): The list of projections for the dataset.
        selections (list): The list of selections for the dataset.
        operations (list): The list of operations for the dataset.
        query (str): The built query for the dataset.
        metadata (Metadata): Metadata object.
    """

    def __init__(self, latisInstance: LatisInstance, name: str,
                 projections: Optional[List[str]] = None,
                 selections: Optional[List[str]] = None,
                 operations: Optional[List[str]] = None):
        """Initializes the Dataset object and Metadata object.

        Initilizes lists of projections, selections and operations.
        By default these will be empty lists.

        Args:
            latisInstance (LatisInstance): The LaTiS instance from which to
                access this dataset.
            name (str): The name of the dataset.
            projections (list[str], optional): List of projections
                to use.
            selections (list[str], optional): List of selections to use.
            operations (list[str], optional): List of operations to apply.
        """

        self.latisInstance: LatisInstance = latisInstance
        self.name: str = name
        self.projections: list[str] = [] if projections is None else projections
        self.selections: list[str] = [] if selections is None else selections
        self.operations: list[str] = [] if operations is None else operations
        self.query: str = ""

        self.metadata: Metadata = Metadata(latisInstance, self)
        self.buildQuery()

    def select(self, target: str = "time", start: str = "", end: str = "",
               inclusiveStart: bool = True, inclusiveEnd: bool = False) -> "Dataset":
        """
        Defines a selection parameters for the dataset query.

        Args:
            target (str, optional): Target parameter for selection.
                Defaults to 'time'.
            start (str, optional): Start bound for selection. Empty by default.
            end (str, optional): End bound for selection. Empty by default.
            inclusiveStart (bool, optional): If True, start bound is inclusive.
                Defaults to True.
            inclusiveEnd (bool, optional): If True, end bound is inclusive.
                Defaults to False.

        Returns:
            Dataset: The Dataset instance, allowing for method chaining.
        """

        if start:
            startBound = ">" if not inclusiveStart else ">="
            select = target + startBound + str(start)
            self.selections.append(select)

        if end:
            endBound = "<" if not inclusiveEnd else "<="
            select = target + endBound + str(end)
            self.selections.append(select)

        return self

    def project(self, projectionList: list[str]) -> "Dataset":
        """
        Appends a projection list for the dataset query.

        Args:
            projectionList (list[str]): List of projections.

        Returns:
            Dataset: The Dataset instance, allowing for method chaining.
        """

        for p in projectionList:
            self.projections.append(p)
        return self

    def operate(self, operation: str) -> "Dataset":
        """
        Append an operation for the dataset query.

        Args:
            operation (str): Define LaTiS operation.

        Returns:
            Dataset: The Dataset instance, allowing for method chaining.
        """

        self.operations.append(operation)
        return self

    def buildQuery(self) -> str:
        """
        Builds the query for the LaTiS API using the selections,
        projections and operations added.

        Returns:
            str: Query for the LaTiS API.
        """

        self.query = _join_url(self.latisInstance.baseUrl, self.name + '.csv?')

        self.query += ','.join(urllib.parse.quote(p) for p in self.projections)

        for s in self.selections:
            self.query = self.query + '&' + urllib.parse.quote(s)

        for o in self.operations:
            self.query = self.query + '&' + urllib.parse.quote(o)

        return self.query

    def asPandas(self) -> Union[pd.DataFrame, None]:
        """
        Returns data from LaTiS API as pandas dataframe.

        Returns:
            pandas.DataFrame: Data as pandas dataframe.
        """

        self.buildQuery()
        return pd.read_csv(self.query)

    def asXarray(self) -> Union[xr.DataArray, None]:
        """
        Returns data from LaTiS API as xarray dataset.

        Returns:
            xarray.DataArray: Data as xarray dataset.
        """

        self.buildQuery()
        return pd.read_csv(self.query).to_xarray()

    def asNumpy(self) -> Union[np.ndarray, None]:
        """
        Returns data from LaTiS API as numpy array.

        Returns:
            np.ndarray: Data as numpy array.
        """

        self.buildQuery()
        return pd.read_csv(self.query).to_numpy()

    def getFile(self, filename: str, format: str = 'csv') -> None:
        """
        Writes the dataset data to a local file.

        A format such as 'csv' may be specified.

        Args:
            filename (str): Name of file.
            format (str): Format of file. Defaults to 'csv'.
        """

        self.buildQuery()
        suffix = '.' + format
        if '.' not in filename:
            filename += suffix

        if filename is not None:
            csv = requests.get(self.query.replace('.csv', suffix)).text
            f = open(filename, 'w')
            f.write(csv)

    def clearProjections(self) -> None:
        """Clears the list of projections for the dataset."""
        self.projections = []

    def clearSelections(self) -> None:
        """Clears the list of selections for the dataset."""
        self.selections = []

    def clearOperations(self) -> None:
        """Clears the list of operations for the dataset."""
        self.operations = []


class Metadata:
    """A class that represents metadata for a dataset.

    Attributes:
        properties (dict): A dictionary of metadata properties of the dataset,
            where keys are variable identifiers, and values are the respective
            variable metadata.
    """

    def __init__(self, latisInstance: LatisInstance, dataset: Dataset):
        """Initializes the Metadata object; retrieves the metadata properties.

        Retrieves metadata from the provided LaTiS instance and dataset. The
        retrieval method depends on the version of LaTiS being used.

        Args:
            latisInstance (LatisInstance): The LaTiS instance from which to
                retrieve metadata.
            dataset (Dataset): The dataset for which to retrieve metadata.
        """

        self.properties: dict = {}

        if latisInstance.latis3:
            q = _join_url(latisInstance.baseUrl, dataset.name + '.meta')
            variables = pd.read_json(q)['variable']
            for i in range(len(variables)):
                self.properties[variables[i]['id']] = variables[i]
        else:
            q = _join_url(latisInstance.baseUrl, dataset.name + '.jsond?first()')
            self.properties = pd.read_json(q).loc["metadata"]


def _join_url(base_url, *paths):
    """
    Joins and formats a base url with one or more paths.

    Args:
        base_url: The base url to join with.
        *paths: One or more paths to join with.

    Returns:
        The joined url (with no trailing slash).
    """
    urlParts = [base_url.rstrip("/")]
    urlParts.extend(path.strip("/") for path in paths)
    return "/".join(urlParts)
